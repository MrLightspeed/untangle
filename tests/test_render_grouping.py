"""Focused checks for feature-aware directory nodes in wiring maps."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

sys_path = Path(__file__).resolve().parents[1] / "skills/untangle/scripts/untangle_renderer/layout.py"
SPEC = importlib.util.spec_from_file_location("untangle_layout_grouping", sys_path)
assert SPEC is not None and SPEC.loader is not None
layout = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(layout)


def snapshot(memberships: dict[str, tuple[str, ...]]) -> dict[str, object]:
    files = list(memberships)
    return {
        "files": files,
        "edges": [
            {"file": path, "feature": feature}
            for path, features in memberships.items()
            for feature in features
        ],
    }


class FeatureAwareGroupingTests(unittest.TestCase):
    def test_large_test_directory_splits_by_shared_feature_membership(self):
        features = [{"id": f"f{index}", "label": f"Feature {index}"} for index in range(7)]
        features.append({"id": "shared", "label": "Shared support"})
        memberships = {
            f"tests/test_case_{index:02}.py": (
                f"f{index % 7}", "shared"
            ) if index % 3 == 0 else (f"f{index % 7}",)
            for index in range(30)
        }
        memberships["scripts/run.py"] = ("f0",)
        memberships["scripts/check.py"] = ("f1",)
        after_memberships = dict(memberships)
        after_memberships["tests/test_case_00.py"] = ("f1", "shared")
        after_memberships["tests/test_new.py"] = ("f6",)
        before = snapshot(memberships)
        after = snapshot(after_memberships)

        groups, grouped = layout._union_groups(before, after, features)
        repeated, repeated_grouped = layout._union_groups(before, after, features)

        self.assertTrue(grouped)
        self.assertTrue(repeated_grouped)
        self.assertEqual(groups, repeated)
        self.assertLessEqual(len(groups), 18)
        members = [path for group in groups for path in group["members"]]
        self.assertCountEqual(members, set(memberships) | set(after_memberships))
        self.assertEqual(len(members), len(set(members)))
        test_groups = [group for group in groups if group["key"].startswith("dir:tests:features:")]
        self.assertGreater(len(test_groups), 1)
        self.assertTrue(any("Feature" in group["label"] for group in test_groups))
        self.assertTrue(any("Shared" in group["label"] for group in test_groups))
        scripts_group, = [group for group in groups if group["key"] == "dir:scripts"]
        self.assertEqual(scripts_group["members"], ["scripts/run.py", "scripts/check.py"])

        group_for_file = {
            path: group["key"] for group in groups for path in group["members"]
        }
        for current in (before, after):
            active_edges = {
                (edge["feature"], edge["file"]) for edge in current["edges"]
            }
            represented = {
                (edge["feature"], group_for_file[edge["file"]])
                for edge in current["edges"]
            }
            expected = {
                (feature, group["key"])
                for group in groups
                for feature in {item[0] for item in active_edges if item[1] in group["members"]}
            }
            self.assertEqual(represented, expected)

    def test_homogeneous_large_directory_keeps_one_folder_node(self):
        members = {f"tests/test_case_{index:02}.py": ("poll",) for index in range(30)}
        features = [{"id": "poll", "label": "Polling"}]

        groups, _ = layout._union_groups(snapshot(members), None, features)

        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["key"], "dir:tests")
        self.assertEqual(groups[0]["members"], list(members))

    def test_unconnected_members_remain_visible_when_directory_is_split(self):
        members = {f"tests/test_case_{index:02}.py": () for index in range(24)}
        members["tests/test_linked.py"] = ("poll",)
        features = [{"id": "poll", "label": "Polling"}]

        groups, _ = layout._union_groups(snapshot(members), None, features)

        self.assertEqual(len(groups), 2)
        self.assertTrue(any("Unconnected" in group["label"] for group in groups))
        self.assertCountEqual(
            [path for group in groups for path in group["members"]], members
        )

    def test_old_call_shape_keeps_directory_groups(self):
        members = {f"tests/test_case_{index:02}.py": ("poll",) for index in range(30)}

        groups, _ = layout._union_groups(snapshot(members), None)

        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["key"], "dir:tests")


if __name__ == "__main__":
    unittest.main()
