def define(author):
    operations = (
        ("fit_affine", "affine_estimation", "fit", "fitted", ("quantity_math",)),
        ("residual_feasibility", "affine_estimation", "residual", "supported", ("quantity_math",)),
        ("evaluate_observations", "empirical", "run", "supported", ("quantity_math",)),
        ("convert_units", "quantity_math", "convert", "converted", ()),
        ("adapt_affine", "quantity_math", "adapt", "adapted", ()),
        ("bound_affine_error", "quantity_math", "bound_error", "supported", ()),
        ("propagate_covariance", "quantity_math", "covariance", "supported", ()),
    )
    for name, source, function, check, modules in operations:
        author.calculation(name, source + ".py", function, check, modules, {"cvc5": "1.4.2"})
