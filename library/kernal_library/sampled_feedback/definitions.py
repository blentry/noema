import json

from kernal.store import encode
from kernal_library.authoring import composition, port


REFERENCE_CHECKER = "reference.py"


def define(author):
    group = ["mechatronics"]
    base = "ncap://local.noema/mechatronics/"
    calibration = port("calibration", "sensor_calibration", "in")
    sensor = author.add(
        base + "calibrate_sensor",
        "Read the feedback observation direction",
        [calibration],
        port("sensor", "sensor_direction", "out"),
        author.checker("direction", "simulation"),
        author.bound("calibration.py", "run"),
        group,
    )
    for subject, label in (
        ("cartpole", "inverted pendulum"),
        ("line_follower", "line-following vehicle"),
    ):
        model = json.loads(author.resources.joinpath(subject + ".json").read_bytes())
        plant = author.add(
            base + subject + "_plant",
            "Plant and controller for the " + label,
            [],
            port("model", "feedback_model", "out", subject),
            "urn:noema:check:material.present",
            {
                "kind": "data",
                "id": "data",
                "blob_ref": author.store.blob(encode(model)),
                "media_type": "application/json",
                "source_revision": "fixed model equations v1",
            },
            group,
        )
        requirements = {"scipy": "1.18.1", "numpy": "2.5.5"}
        rollout = author.add(
            base + subject + "_rollout",
            "Integrate the " + label + " feedback model",
            [
                port("model", "feedback_model", "in", subject),
                port("sensor", "sensor_direction", "in"),
            ],
            port("trace", "trajectory", "out", subject),
            author.checker("trajectory", "simulation"),
            author.bound("model.py", "simulate", packages=requirements),
            group,
        )
        output = port("report", subject + "_report", "out", subject)
        check = author.checker(subject, "simulation")
        summary = author.add(
            base + subject + "_summary",
            "Measure the " + label + " response",
            [port("trace", "trajectory", "in", subject)],
            output,
            check,
            author.bound(
                "model.py", "measure", packages=requirements, parameters={"subject": subject}
            ),
            group,
        )
        author.add(
            base + subject,
            "Simulate and evaluate the " + label,
            [calibration],
            output,
            check,
            composition(
                [("plant", plant), ("sensor", sensor), ("simulate", rollout), ("measure", summary)],
                [
                    ("plant.model", "simulate.model"),
                    ("$in.calibration", "sensor.calibration"),
                    ("sensor.sensor", "simulate.sensor"),
                    ("simulate.trace", "measure.trace"),
                    ("measure.report", "$out.report"),
                ],
            ),
            group,
        )


def methods(author):
    children = {c["id"]: c for c in author.members}
    result = []
    for root in author.members:
        impl = root["realizations"][0]
        if impl["kind"] != "composite":
            continue
        subgoals = []
        for ref in impl["children"]:
            child = children[ref["id"]]
            evidence = "test" if child["realizations"][0]["kind"] == "data" else "simulation"
            subgoals.append(
                {
                    "order": "seq",
                    "goal": {
                        "target": child["title"],
                        "outputs": child["interface"]["outputs"],
                        "acceptance": [
                            dict(p, evidence_kind=evidence, min_grade=2)
                            for p in child["contract"]["post"]
                        ],
                    },
                }
            )
        result.append(
            {
                "schema": "noema.method/1",
                "id": root["id"].rsplit("/", 1)[0] + "/method/" + root["id"].rsplit("/", 1)[1],
                "goal_pattern": {
                    "outputs": root["interface"]["outputs"],
                    "acceptance": [
                        dict(p, evidence_kind="simulation", min_grade=2)
                        for p in root["contract"]["post"]
                    ],
                },
                "subgoals": subgoals,
                "strategy": "Search from the required report to the trajectory and its inputs.",
            }
        )
    return result
