"""English terms for scientific and engineering components."""

TYPE = "urn:noema:type:"
QUANTITY = "http://qudt.org/vocab/quantitykind/"
LOCAL_QUANTITY = "urn:noema:quantity:"
SUBJECT = "urn:noema:subject:"
RESOURCE = "urn:noema:resource:"

QUANTITIES = {
    "temperature": QUANTITY + "Temperature",
    "length": QUANTITY + "Length",
    "mass": QUANTITY + "Mass",
    "voltage": QUANTITY + "Voltage",
    "energy": QUANTITY + "Energy",
    "torque": QUANTITY + "Torque",
    "time": QUANTITY + "Time",
    "pressure": QUANTITY + "Pressure",
    "power": QUANTITY + "Power",
    "acceleration": QUANTITY + "Acceleration",
    "capacitance": QUANTITY + "Capacitance",
    "resistance": QUANTITY + "Resistance",
    "molality": LOCAL_QUANTITY + "molality",
    "specific_amount": LOCAL_QUANTITY + "amount_per_mass_of_solution",
}

# The example describes a concrete use of the term, including formats whose payload is bytes.
ARTIFACTS = {
    "qualification_reference": (
        "Independent qualification reference material",
        "Certified values, expected outputs or an analytic reference.",
    ),
    "python_source": (
        "UTF-8 Python module source bytes",
        "A local module defining run(inputs, parameters).",
    ),
    "tool_versions": (
        "Software tool and environment inventory",
        "Versions of KiCad, Python and ngspice used in a workbench run.",
    ),
    "sensor_calibration": (
        "Observation polarity supplied for a feedback model",
        'A calibration declaring {"sign": 1}.',
    ),
    "sensor_direction": (
        "Checked sign of the observed feedback signal",
        "Positive or negative observation direction after calibration.",
    ),
    "feedback_model": (
        "Plant and controller parameters for a feedback model",
        "State and gain parameters for a cartpole rollout.",
    ),
    "trajectory": (
        "Time series of simulated feedback-model states",
        "The states over 251 cartpole simulation samples.",
    ),
    "cartpole_report": (
        "Cartpole control simulation acceptance results",
        "Late angle error and peak cart travel.",
    ),
    "line_follower_report": (
        "Line-following control simulation acceptance results",
        "Tracking error measured on a simulated vehicle path.",
    ),
    "nist_strd_data_file": (
        "Original NIST Statistical Reference Datasets text bytes",
        "The Misra1a observations and certified fit parameters.",
    ),
    "nonlinear_fit_report": (
        "Parameters and residuals from a nonlinear fit",
        "The fitted Misra1a curve and residual sum of squares.",
    ),
    "water_loop_settings": (
        "Controller settings and thermal operating parameters",
        "Heater power and sampling period in the circulating-water simulation.",
    ),
    "temperature": (
        "Numeric temperature reading with declared scale and role",
        "Initial temperature of the specified water sample.",
    ),
    "water_composition": (
        "Concentrations and pH describing a water sample",
        "Calcium and sulfate in millimoles per kilogram of water.",
    ),
    "water_thermal_trajectory": (
        "State history of a simulated thermal loop",
        "Water temperature and heater switching times.",
    ),
    "water_speciation": (
        "Aqueous equilibrium calculation outputs",
        "Gypsum saturation and charge balance for the sample.",
    ),
    "water_loop_report": (
        "Acceptance results for a circulating-water system",
        "Control error and aqueous equilibrium checks for the water loop.",
    ),
    "cantilever_geometry": (
        "Beam dimensions, elastic properties and mesh settings",
        "Length in millimetres and Young's modulus in megapascals.",
    ),
    "weighing_load_sweep": (
        "Loads and direction for a simulated scale",
        "Calibration and held-out loads with gravity and force direction.",
    ),
    "strain_gauge_bridge_config": (
        "Wiring, calibration and sampling settings for a strain bridge",
        "Bridge polarity and calibration loads for a beam scale.",
    ),
    "cantilever_step": (
        "STEP exchange-file bytes describing a cantilever solid",
        "The CAD solid supplied to Gmsh for meshing.",
    ),
    "quadratic_brick_models": (
        "Quadratic brick meshes for the beam model",
        "Coarse and fine meshes with the source solid digest.",
    ),
    "cantilever_response": (
        "Predicted cantilever displacement and strain",
        "Two-resolution deflection and gauge response to the load sweep.",
    ),
    "strain_bridge_response": (
        "Simulated bridge output and calibration endpoints",
        "Bridge voltage at both calibration loads.",
    ),
    "scale_report": (
        "Acceptance results for a simulated electronic scale",
        "Maximum error on held-out masses in the load sweep.",
    ),
    "voltage_series": (
        "Sampled voltage with filter and calibration parameters",
        "A bridge trace passed to the shared ADC instrument.",
    ),
    "adc_measurement": (
        "Digitized samples and calibrated readings",
        "ADC codes and calibrated quantities from one instrument run.",
    ),
    "calcium_molality": (
        "Calcium amount per mass of solvent water",
        "Millimoles of dissolved calcium per kilogram water.",
    ),
    "calcium_mass_fraction_concentration": (
        "Calcium amount per total mass of solution",
        "Millimoles of dissolved calcium per kilogram of solution.",
    ),
    "water_mass": (
        "Mass of the solvent water in one sample",
        "Mass of water used to prepare the solution.",
    ),
    "solution_mass": ("Total mass of a solution sample", "Combined mass of solvent and solutes."),
    "device_ticks": (
        "Integer counts on a device clock",
        "A counter value relative to device startup.",
    ),
    "clock_anchor": (
        "Calibration relating a device clock to UTC",
        "A UTC timestamp paired with a device count and tick rate.",
    ),
    "utc_seconds": (
        "Timestamp in seconds with a UTC reference",
        "UTC time calculated from a synchronized device counter.",
    ),
    "water_loop_system": (
        "Model of a thermostatically controlled circulating-water system",
        "The water-loop system represented by a checked simulation.",
    ),
    "electronic_scale_system": (
        "Model of a strain-gauge cantilever electronic scale",
        "The electronic scale represented by a checked simulation.",
    ),
}

CALCULATIONS = {
    "solve_integer": "integer equation solving",
    "verify_function": "verification of an integer function against its specification",
    "synthesize_function": "construction of an integer function from a grammar and specification",
    "convert_units": "calculation of an exact affine unit transform",
    "adapt_affine": "adaptation of an affine model between declared coordinates",
    "bound_affine_error": "bounding affine approximation error over a finite interval",
    "propagate_covariance": "covariance propagation through an affine model",
    "fit_affine": "weighted least-squares estimation of an affine model",
    "residual_feasibility": "checking feasibility of affine residual bounds",
    "evaluate_observations": "checking model predictions against observation records",
}


def domain_package(dependencies=()):
    groups = {
        "math": ["science"],
        "statistics": ["science"],
        "mechatronics": ["engineering"],
        "transforms": ["science", "engineering"],
        "water": ["engineering"],
        "scale": ["mechatronics"],
        "systems": ["engineering"],
    }
    terms = [
        {
            "id": "urn:noema:category:" + name,
            "kind": "category",
            "label": name.capitalize(),
            "definition": definition,
            "example": name,
            "parents": ["urn:noema:category:" + parent for parent in groups.get(name, [])],
        }
        for name, definition in (
            ("engineering", "Engineering systems and their design tools."),
            ("science", "Scientific data and numerical methods."),
            ("math", "Mathematical methods and formal calculations."),
            ("statistics", "Statistical estimation and reference data."),
            ("mechatronics", "Mechanical, electronic and control engineering."),
            ("transforms", "Conversions between typed material representations."),
            ("water", "Thermal and chemical water-system models."),
            ("scale", "Elastic weighing-instrument models."),
            ("systems", "Complete engineering systems."),
        )
    ]

    for slug, (definition, example) in ARTIFACTS.items():
        terms.append(
            {
                "id": TYPE + slug,
                "kind": "artifact_type",
                "label": slug.replace("_", " "),
                "definition": definition,
                "example": example,
                "encoding": "bytes"
                if slug in {"python_source", "nist_strd_data_file", "cantilever_step"}
                else "json",
            }
        )
    for operation, description in CALCULATIONS.items():
        for kind, label, detail in (
            ("request", "Inputs", "submitted to"),
            ("report", "Result", "returned by"),
        ):
            terms.append(
                {
                    "id": TYPE + operation + "_" + kind,
                    "kind": "artifact_type",
                    "label": f"{operation.replace('_', ' ')} {kind}",
                    "encoding": "json",
                    "definition": f"{label} for {description}.",
                    "example": f"The {kind} document {detail} the {operation} component.",
                }
            )
    for slug, label, definition in (
        ("cartpole", "Inverted pendulum", "A cart with a pivoted inverted pendulum."),
        ("line_follower", "Line-following vehicle", "A vehicle steered to track a reference line."),
        (
            "water_loop_system",
            "Water-loop system",
            "A thermostatically controlled circulating-water system.",
        ),
        (
            "electronic_scale_system",
            "Electronic scale",
            "A strain-gauge cantilever weighing system.",
        ),
    ):
        terms.append(
            {
                "id": SUBJECT + slug,
                "kind": "subject_type",
                "label": label,
                "definition": definition,
                "example": f"The subject of the {slug} control model.",
            }
        )
    terms.append(
        {
            "id": RESOURCE + "nist-misra1a",
            "kind": "resource",
            "label": "NIST Misra1a",
            "definition": "The NIST Misra1a nonlinear regression reference dataset.",
            "example": "The original pressure and volume observations in Misra1a.dat.",
        }
    )
    local_quantities = {
        "molality": (
            "Amount of dissolved substance per mass of solvent water",
            "The millimole amount of a solute divided by the mass of solvent water.",
        ),
        "specific_amount": (
            "Amount of dissolved substance per mass of the complete solution",
            "The millimole amount of a solute divided by the mass of solution.",
        ),
    }
    for slug, (label, definition) in local_quantities.items():
        terms.append(
            {
                "id": quantity_ref(slug),
                "kind": "quantity_kind",
                "label": label,
                "definition": definition,
                "example": "The two reference masses must be identified separately.",
                "dimension": "http://qudt.org/vocab/dimensionvector/A1E0L0I0M-1H0T0D0",
            }
        )
    mappings = [
        {
            "source": quantity_ref(slug),
            "target": QUANTITY + "AmountOfSubstancePerMass",
            "relation": "refines",
            "basis": "This local quantity preserves the amount-per-mass unit dimension and fixes the denominator substance.",
        }
        for slug in local_quantities
    ]
    package = {
        "schema": "noema.package/3",
        "id": "urn:noema:vocabulary:scientific-engineering",
        "version": "1.0.0",
        "created_at": "2026-11-26T00:00:00Z",
        "vocabulary": {"prefixes": {}, "terms": terms, "mappings": mappings},
    }
    if dependencies:
        package["dependencies"] = sorted(set(dependencies))
    return package


def quantity_ref(slug):
    return QUANTITIES.get(slug, LOCAL_QUANTITY + slug)
