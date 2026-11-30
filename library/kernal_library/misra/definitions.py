from kernal_library.authoring import composition, port


def define(author):
    base = "ncap://local.noema/statistics/"
    group = ["statistics"]
    resource = {"resource": "urn:noema:resource:nist-misra1a"}
    observations = author.add(
        base + "misra1a_data",
        "NIST Misra1a pressure and volume observations",
        [],
        port("observations", "nist_strd_data_file", "out", resource),
        "urn:noema:check:material.present",
        {
            "kind": "data",
            "id": "data",
            "blob_ref": author.source("Misra1a.dat"),
            "media_type": "text/plain",
            "source_revision": "8679e2dd54906496437605a047f5de81677ab056bdc73cfa56374a230be72974",
        },
        group,
        license="NOASSERTION",
    )
    output = port("report", "nonlinear_fit_report", "out", resource)
    check = author.checker("reference")
    fit = author.add(
        base + "misra1a_fit",
        "Fit the Misra1a exponential adsorption curve",
        [port("observations", "nist_strd_data_file", "in", resource)],
        output,
        check,
        author.bound("fit.py", "run", packages={"scipy": "1.18.1", "numpy": "2.5.5"}),
        group,
    )
    author.add(
        base + "misra1a",
        "Reproduce the NIST Misra1a reference",
        [],
        output,
        check,
        composition(
            [("data", observations), ("fit", fit)],
            [("data.observations", "fit.observations"), ("fit.report", "$out.report")],
        ),
        group,
    )
