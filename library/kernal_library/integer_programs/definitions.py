REFERENCE_CHECKER = "reference.py"


def define(author):
    for name, function in (("verify_function", "verify"), ("synthesize_function", "construct")):
        author.calculation(name, "functions.py", function, "verified", packages={"cvc5": "1.4.2"})
