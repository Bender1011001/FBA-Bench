"""Keep the executed offline notebook usable without a live service or extra libraries."""

import json
from pathlib import Path


def test_walkthrough_matches_checked_in_results():
    root = Path(__file__).resolve().parents[2]
    book = json.loads((root / "analysis_example.ipynb").read_bytes())
    code = [cell for cell in book["cells"] if cell["cell_type"] == "code"]
    assert [cell["execution_count"] for cell in code] == [1, 2, 3, 4]
    for cell in code:
        compile("".join(cell["source"]), cell["id"], "exec")
        assert cell["outputs"]
        for output in cell["outputs"]:
            assert output["output_type"] == "stream"
            assert output["name"] == "stdout"
    rows = json.loads((root / "experiments/t2_price_response.json").read_bytes())
    stdout = "".join(item for out in code[0]["outputs"] for item in out["text"])
    n = rows["offers_per_condition"]
    assert f"{len(rows['per_seed'])} seeds, {n:,} offers per condition" in stdout
    for point in rows["totals"]:
        assert (
            f"{point['price']:5.2f}   {point['relative']/n:15.2%}    {point['fixed']/n:11.2%}"
            in stdout
        )
    assert "Every seed, price and fill count reproduced." in "".join(
        code[-1]["outputs"][0]["text"]
    )
