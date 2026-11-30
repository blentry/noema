def define(author):
    author.calculation(
        "solve_integer", "equation.py", "run", "solved", packages={"sympy": "1.14.0"}
    )
