"""Minimum grid dose for the supplied 25 °C closed-carbonate model."""

from decimal import Decimal
from math import fsum

KA1 = 10.0 ** -6.352
KA2 = 10.0 ** -10.329
KW = 1e-14
PH_TOL = 1e-12


def equilibrium(sample, acid_volume, acid_moles):
    initial_volume = sample["volume_L"]
    volume = initial_volume + acid_volume
    carbon = sample["carbon_mol_L"] * initial_volume / volume
    sodium = sample["sodium_mol_L"] * initial_volume / volume
    chloride = (sample["chloride_mol_L"] * initial_volume + acid_moles) / volume

    def at_ph(ph):
        h = 10.0 ** -ph
        denominator = h * h + KA1 * h + KA1 * KA2
        co2 = carbon * (h * h / denominator)
        hco3 = carbon * (KA1 * h / denominator)
        co3 = carbon * (KA1 * KA2 / denominator)
        residual = fsum((h, sodium, -chloride, -KW / h, -hco3, -2.0 * co3))
        return h, co2, hco3, co3, residual

    # Higher pH decreases H+ and increases OH- and carbonate anion charge.
    low, high = 0.0, 14.0
    while at_ph(low)[-1] < 0:
        low -= 8.0
    while at_ph(high)[-1] > 0:
        high += 8.0
    for _ in range(60):
        mid = (low + high) / 2.0
        if at_ph(mid)[-1] > 0:
            low = mid
        else:
            high = mid
    ph = (low + high) / 2.0
    h, co2, hco3, co3, residual = at_ph(ph)
    return {
        "sample": sample["name"],
        "acid_volume_L": acid_volume,
        "final_pH": ph,
        "H_mol_L": h,
        "CO2_mol_L": co2,
        "HCO3_mol_L": hco3,
        "CO3_mol_L": co3,
        "carbon_total_mol_L": carbon,
        "charge_residual_mol_L": residual,
        "acid_mol": acid_moles,
    }


def infeasible(batch, ph_max):
    return {
        "answer": {
            "status": "infeasible",
            "sample": batch["sample"],
            "maximum_allowed_acid_mol": batch["acid_mol"],
            "pH_at_maximum_acid": batch["final_pH"],
            "required_pH_max": ph_max,
        }
    }


def run(inputs, parameters):
    problem = inputs["problem"]
    if problem["temperature_C"] != 25.0:
        raise ValueError("The supplied equilibrium constants apply at 25 °C.")
    molarity = Decimal(str(problem["acid_molarity_mol_L"]))
    cap = Decimal(str(problem["maximum_total_acid_mol"]))
    if molarity <= 0 or cap < 0:
        raise ValueError("Acid molarity must be positive and the cap nonnegative.")
    ph_min = problem["target_pH_min"]
    ph_max = problem["target_pH_max"]
    if ph_min > ph_max:
        raise ValueError("The lower pH limit exceeds the upper pH limit.")

    volumes = sorted({Decimal(str(volume)) for volume in problem["allowed_acid_volumes_L"]})
    if not volumes or volumes[0] < 0:
        raise ValueError("The acid grid must contain nonnegative volumes.")
    grid = [(volume, volume * molarity) for volume in volumes if volume * molarity <= cap]
    if not grid:
        raise ValueError("Every grid dose exceeds the total acid cap.")

    trials = []
    selected = []
    for sample in problem["samples"]:
        if sample["volume_L"] <= 0:
            raise ValueError(f'{sample["name"]} requires a positive batch volume.')
        options = [
            (moles, equilibrium(sample, float(volume), float(moles)))
            for volume, moles in grid
        ]
        trials.append(options)
        minimum = next(
            (
                (moles, batch)
                for moles, batch in options
                if ph_min - PH_TOL <= batch["final_pH"] <= ph_max + PH_TOL
            ),
            None,
        )
        if minimum is None:
            last = options[-1][1]
            if last["final_pH"] > ph_max + PH_TOL:
                return infeasible(last, ph_max)
            raise ValueError(
                f'{sample["name"]} cannot reach pH {ph_min}–{ph_max} on the grid. '
                f'Grid endpoints give pH {options[0][1]["final_pH"]:.12g} '
                f'and {last["final_pH"]:.12g}.'
            )
        selected.append(minimum)

    # The batches are independent, so their individual minima minimize the sum.
    total = sum(moles for moles, _ in selected)
    if total > cap:
        for options, (minimum, _) in zip(trials, selected):
            remaining = cap - (total - minimum)
            affordable = [batch for moles, batch in options if moles <= remaining]
            if affordable and affordable[-1]["final_pH"] > ph_max + PH_TOL:
                return infeasible(affordable[-1], ph_max)
        raise ValueError(f"Minimum combined dose {total} mol exceeds the {cap} mol cap.")

    return {
        "answer": {
            "status": "optimal",
            "batches": [batch for _, batch in selected],
            "total_acid_mol": float(total),
        }
    }
