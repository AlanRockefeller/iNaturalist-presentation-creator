from app.models import AnnotationOverrides
from app.project import add_observations
from app.sorting import group_of, insert_sorted, min_faves_for, passes_filters, sort_ids, species_of
from tests.conftest import make_obs
from tests.helpers import norm, project, source

URL = "https://www.inaturalist.org/observations?taxon_id=47170&place_id=1"

OBS = norm(
    make_obs(1, 47702, faves=3, observed_on="2026-01-05", created_at="2026-01-06T00:00:00Z"),   # Psilocybe cyanescens / Strophariaceae
    make_obs(2, 47692, faves=17, observed_on="2025-11-14", created_at="2026-02-01T00:00:00Z"),  # Hygrocybe conica / Hygrophoraceae
    make_obs(3, 47602, faves=0, observed_on="2026-03-01", created_at="2025-12-01T00:00:00Z"),   # Amanita muscaria / Amanitaceae
    make_obs(4, 47693, faves=5, observed_on=None, created_at="2026-03-01T00:00:00Z"),           # Hygrocybe coccinea
    make_obs(5, 47701, faves=17, observed_on="2024-05-05", created_at="2026-04-01T00:00:00Z"),  # Psilocybe sp.
    make_obs(6, None, faves=1, observed_on="2026-02-02", created_at="2026-05-01T00:00:00Z"),    # no taxon
)


def proj(grouping="none", **kw):
    pr = project(source("a", "alice"), source("b", URL), grouping=grouping, **kw)
    return add_observations(pr, list(OBS), OBS, {i: ["a"] for i in OBS}, placement="append")


def test_taxonomic_family_genus_species():
    pr = proj()
    # Amanitaceae; Hygrophoraceae (H. coccinea, H. conica); Strophariaceae
    # (P. cyanescens, Psilocybe sp.); no taxon last
    assert sort_ids(pr.order, OBS, pr, "taxonomic") == [3, 4, 2, 1, 5, 6]
    assert sort_ids(pr.order, OBS, pr, "taxonomic", "desc") == [6, 5, 1, 2, 4, 3]


def test_taxonomic_uses_name_override():
    pr = proj()
    states = {s.id: s for s in pr.observations}
    states[4] = states[4].model_copy(update={"overrides": AnnotationOverrides(scientific="Hygrocybe zzz")})
    pr = pr.model_copy(update={"observations": list(states.values())})
    order = sort_ids(pr.order, OBS, pr, "taxonomic")
    assert order.index(2) < order.index(4)


def test_favorites_sort_descending_with_taxonomic_ties():
    pr = proj()
    assert sort_ids(pr.order, OBS, pr, "favorites", "desc") == [2, 5, 4, 1, 6, 3]
    assert sort_ids(pr.order, OBS, pr, "favorites", "asc") == [3, 6, 1, 4, 2, 5]


def test_date_sorts_and_missing_dates_last():
    pr = proj()
    assert sort_ids(pr.order, OBS, pr, "observed_on", "asc") == [5, 2, 1, 6, 3, 4]
    assert sort_ids(pr.order, OBS, pr, "created_at", "asc") == [3, 1, 2, 4, 5, 6]
    # Descending too: no date is still last, not first.
    assert sort_ids(pr.order, OBS, pr, "observed_on", "desc") == [3, 6, 1, 2, 5, 4]


def test_rarity_without_counts_last_in_both_directions():
    obs = norm(make_obs(1, 47702), make_obs(2, 47692), make_obs(3, 47602))
    obs[1]["rare"] = {"world": 40}
    obs[3]["rare"] = {"world": 7}
    pr = proj()
    assert sort_ids([1, 2, 3], obs, pr, "rarity", "asc") == [3, 1, 2]
    assert sort_ids([1, 2, 3], obs, pr, "rarity", "desc") == [1, 3, 2]


def test_month_sort_ignores_the_year():
    pr = proj()
    # January, February, March, May 2024, November 2025, then no date.
    assert sort_ids(pr.order, OBS, pr, "month", "asc") == [1, 6, 3, 5, 2, 4]
    obs = norm(
        make_obs(1, 47702, observed_on="2026-10-20"),
        make_obs(2, 47692, observed_on="2024-10-03"),
        make_obs(3, 47602, observed_on="2025-10-03"),
        make_obs(4, 47693, observed_on="2027-10-02"),  # earlier day, later year
    )
    assert sort_ids([1, 2, 3, 4], obs, pr, "month") == [4, 2, 3, 1]
    # Descending: December first, and no date still last.
    assert sort_ids(pr.order, OBS, pr, "month", "desc") == [2, 5, 3, 6, 1, 4]


def test_original_order_and_random():
    pr = proj()
    ws = {"source_results": {"a": [5, 3, 1], "b": [6, 2, 4, 3]}}
    assert sort_ids(pr.order, OBS, pr, "original", "asc", ws) == [5, 3, 1, 6, 2, 4]
    r1 = sort_ids(pr.order, OBS, pr, "random", seed=7)
    assert sorted(r1) == sorted(pr.order)
    assert r1 == sort_ids(pr.order, OBS, pr, "random", seed=7)


def test_grouping_by_family_puts_groups_first():
    pr = proj(grouping="family")
    order = sort_ids(pr.order, OBS, pr, "favorites", "desc")
    labels = [group_of(OBS[i], None, "family", pr)[1] for i in order]
    assert labels == ["Amanitaceae", "Hygrophoraceae", "Hygrophoraceae", "Strophariaceae", "Strophariaceae", "Unclassified"]
    assert order == [3, 2, 4, 5, 1, 6]  # favorites desc inside each family


def test_grouping_by_genus_and_source():
    pr = proj(grouping="genus")
    assert group_of(OBS[5], None, "genus", pr)[1] == "Psilocybe"
    pr = proj(grouping="source")
    st = {s.id: s for s in pr.observations}
    st6 = st[6].model_copy(update={"source_ids": ["b"]})
    assert group_of(OBS[6], st6, "source", pr)[1] == pr.sources[1].label
    assert group_of(OBS[1], st[1], "source", pr)[1] == "alice"


def test_species_of():
    def name(text):
        return species_of({"inat_name": text}, None)
    assert name("Amanita muscaria") == "Amanita muscaria"
    assert name("Amanita muscaria var. guessowii") == "Amanita muscaria"
    assert name("Pinus contorta subsp. murrayana") == "Pinus contorta"
    assert name("Amanita sp. 'CA01'") == "Amanita sp. 'CA01'"  # provisional
    assert name("Amanita muscaria complex") == "Amanita muscaria complex"
    for text in ("Amanita sp.", "Amanita sect. Amanita", "sect. Amanita", "Amanitaceae", ""):
        assert name(text) == ""


def test_grouping_by_species_sorts_by_date_inside_each_species():
    extra = norm(
        make_obs(7, 47692, observed_on="2023-09-01"),  # Hygrocybe conica, earlier
        make_obs(8, 47692, observed_on=None),          # Hygrocybe conica, no date
    )
    obs = {**OBS, **extra}
    pr = project(source("a", "alice"), grouping="species")
    pr = add_observations(pr, list(obs), obs, {i: ["a"] for i in obs}, placement="append")
    order = sort_ids(pr.order, obs, pr, "observed_on", "asc")
    states = {s.id: s for s in pr.observations}
    labels = [group_of(obs[i], states[i], "species", pr)[1] for i in order]
    assert labels == ["Amanita muscaria", "Hygrocybe coccinea", "Hygrocybe conica", "Hygrocybe conica",
                      "Hygrocybe conica", "Psilocybe cyanescens", "Unclassified", "Unclassified"]
    assert order[2:5] == [7, 2, 8]  # oldest first, no date last
    # A user's name decides the group.
    states[5] = states[5].model_copy(update={"overrides": AnnotationOverrides(scientific="Psilocybe sp. 'PNW01'")})
    assert group_of(obs[5], states[5], "species", pr)[1] == "Psilocybe sp. 'PNW01'"


def test_species_spellings_do_not_interleave_under_a_date_sort():
    obs = norm(*(make_obs(i, 47602, observed_on=f"2026-01-0{i}") for i in (1, 2, 3)))
    pr = project(source("a", "alice"), grouping="species")
    pr = add_observations(pr, [1, 2, 3], obs, {i: ["a"] for i in obs}, placement="append")
    states = {s.id: s for s in pr.observations}
    states[2] = states[2].model_copy(update={"overrides": AnnotationOverrides(scientific="amanita muscaria")})
    pr = pr.model_copy(update={"observations": list(states.values())})
    order = sort_ids(pr.order, obs, pr, "observed_on", "asc")
    labels = [group_of(obs[i], states[i], "species", pr)[1] for i in order]
    assert labels == ["Amanita muscaria", "Amanita muscaria", "amanita muscaria"]


def test_min_favorites_filter():
    pr = proj(min_faves=5)
    st = {s.id: s for s in pr.observations}
    assert [i for i in pr.order if passes_filters(OBS[i], st[i], pr)] == [2, 4, 5]
    pr = proj(min_faves=0)
    st = {s.id: s for s in pr.observations}
    assert all(passes_filters(OBS[i], st[i], pr) for i in pr.order)


def _with_sources(pr, a=None, b=None, b_enabled=True, both=()):
    """Set each source's min_faves; observations in `both` are found by a and b, the rest by a."""
    srcs = [pr.sources[0].model_copy(update={"min_faves": a}),
            pr.sources[1].model_copy(update={"min_faves": b, "enabled": b_enabled})]
    states = [s.model_copy(update={"source_ids": ["a", "b"] if s.id in both else ["a"]}) for s in pr.observations]
    return pr.model_copy(update={"sources": srcs, "observations": states})


def _kept(pr):
    st = {s.id: s for s in pr.observations}
    return [i for i in pr.order if passes_filters(OBS[i], st[i], pr)]


def test_source_min_favorites_overrides_the_project_setting():
    # faves: 1->3, 2->17, 3->0, 4->5, 5->17, 6->1
    assert _kept(_with_sources(proj(min_faves=0), a=5)) == [2, 4, 5]
    assert _kept(_with_sources(proj(min_faves=5), a=0)) == [1, 2, 3, 4, 5, 6]
    # None falls back to the project setting
    assert _kept(_with_sources(proj(min_faves=5), a=None)) == [2, 4, 5]
    st = {s.id: s for s in proj().observations}
    assert min_faves_for(st[1], _with_sources(proj(min_faves=4), a=None)) == 4


def test_observation_in_two_sources_uses_the_lower_minimum():
    pr = _with_sources(proj(), a=10, b=2, both=(1, 6))
    assert _kept(pr) == [1, 2, 5]  # 1 (3 faves) passes through b; 6 (1 fave) fails both
    # A disabled source's minimum does not count
    pr = _with_sources(proj(), a=10, b=0, b_enabled=False, both=(1, 6))
    assert _kept(pr) == [2, 5]


def test_unavailable_placeholders_sort_last():
    pr = proj()
    partial = {k: v for k, v in OBS.items() if k != 2}
    assert sort_ids(pr.order, partial, pr, "taxonomic")[-1] == 2


def test_resort_preserves_selections_and_overrides():
    pr = proj()
    states = {s.id: s for s in pr.observations}
    states[1] = states[1].model_copy(update={"selected_photo_ids": [], "overrides": AnnotationOverrides(scientific="X")})
    pr = pr.model_copy(update={"observations": list(states.values())})
    pr2 = pr.model_copy(update={"order": sort_ids(pr.order, OBS, pr, "favorites", "desc")})
    st2 = {s.id: s for s in pr2.observations}
    assert st2[1].selected_photo_ids == [] and st2[1].overrides.scientific == "X"
    assert pr2.settings == pr.settings


def test_insert_sorted_keeps_manual_order():
    base = {k: v for k, v in OBS.items() if k in (1, 2, 3, 6)}
    pr = project(source("a", "alice"))
    pr = add_observations(pr, [6, 1, 3, 2], base, {}, placement="append")  # hand-arranged
    assert pr.order == [6, 1, 3, 2]
    pr = pr.model_copy(update={"settings": pr.settings.model_copy(update={
        "sort": pr.settings.sort.model_copy(update={"key": "custom", "base_key": "taxonomic"})})})
    new = insert_sorted(pr.order, [4, 5], OBS, pr)
    # taxonomic: 3 Amanita, 4 H. coccinea, 2 H. conica, 1 P. cyanescens, 5 Psilocybe sp., 6
    # 4 follows 3 (its taxonomic predecessor), 5 follows 1; existing order untouched
    assert new == [6, 1, 5, 3, 4, 2]
    assert [i for i in new if i not in (4, 5)] == pr.order


def test_add_observations_append_vs_sorted():
    base = {k: v for k, v in OBS.items() if k in (1, 3)}
    pr = add_observations(project(source("a", "alice")), [3, 1], base, {}, placement="append")
    appended = add_observations(pr, [4], OBS, {}, placement="append")
    assert appended.order == [3, 1, 4]
    sorted_in = add_observations(pr, [4], OBS, {}, placement="sorted")
    assert sorted_in.order == [3, 4, 1]
