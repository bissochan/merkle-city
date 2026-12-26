"""A city's identity in a few fields."""

from merkle_city.core.plan import build_plan, root_leaves
from merkle_city.summary import summary


def city(root: str) -> dict:
    r = bytes.fromhex(root)
    return summary(build_plan(root_leaves(r), r))


def test_the_summary_names_the_terrain_and_the_sights_of_the_mountain():
    # Three cities of the site's gallery.
    flat = city("9ccaf41f6d472640ba1b3e1d84a8ea37f417f400e62bcadce1e91879100578ae")
    assert (flat["terrain"], flat["sights"]) == ("flat", [])
    slope = city("513cb4efbc83075adb2b4714322cd7d07079413b238ef2f364c2964d1cdd334b")
    assert (slope["terrain"], slope["sights"]) == ("hillside", [])
    mountain = city("d4070709f08b49fac22a10df4cbcf60a5eda08b0d82ac083a4aa3dc54a3d7ccd")
    assert (flat["view"], slope["view"]) == ("southwest", "northeast")
    assert mountain["terrain"] == "mountain" and mountain["sights"][0] == "relay"
