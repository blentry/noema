"""Search across published components and explain unresolved branches in the goal graph."""

from tests.vocabulary_fixtures import BASE, ProtocolCase, component


class ProjectSearchTests(ProtocolCase):
    def test_material_shared_by_two_outputs_is_planned_once_and_missing_branch_blocks_both(self):
        self.publish(
            component("shared", provides=":Common", properties=":shared n:requires :Raw .")
        )
        for name in ("Left", "Right"):
            self.publish(
                component(
                    name, provides=f":{name}Output", properties=f":{name} n:requires :Common ."
                )
            )
        blocked = self.result("plan", goal=self.goal("n:requires :LeftOutput, :RightOutput"))
        self.assertEqual(blocked["status"], "blocked")
        self.assertTrue(any(d.get("required") == BASE + "Raw" for d in blocked["near_matches"]))
        goal = self.goal("n:requires :RightOutput, :LeftOutput ; n:available :Raw", name="supplied")
        ready = self.result("plan", goal=goal)
        self.assertEqual(ready["status"], "ready")
        (route,) = ready["candidates"]
        names = [s["component"] for s in route["steps"]]
        self.assertEqual(names[0], BASE + "shared")
        self.assertCountEqual(names, [BASE + "shared", BASE + "Left", BASE + "Right"])
        self.assertEqual(
            {o["required"] for o in route["outputs"]}, {BASE + "LeftOutput", BASE + "RightOutput"}
        )
        self.assertEqual(self.result("plan", goal=goal)["selected"], route["id"])
