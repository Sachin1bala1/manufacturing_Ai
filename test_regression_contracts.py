from io import BytesIO

from fastapi.testclient import TestClient

from predictive_maintenance.main import app


client = TestClient(app)


def _upload_sample_session() -> dict:
    csv_bytes = b"time,W1,W2\n1,10,12\n2,20,22\n3,30,32\n4,40,42\n"
    response = client.post(
        "/api/upload",
        files={"file": ("sample.csv", BytesIO(csv_bytes), "text/csv")},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["sessionId"]
    assert payload["rowCount"] == 4
    assert payload["columns"] == ["time", "W1", "W2"]
    return payload


def test_upload_session_data_and_formula_contracts():
    session = _upload_sample_session()
    session_id = session["sessionId"]

    preview_response = client.get(f"/api/session/{session_id}/data?offset=0&limit=10")
    assert preview_response.status_code == 200, preview_response.text
    preview_payload = preview_response.json()
    assert preview_payload["columns"] == ["time", "W1", "W2"]
    assert len(preview_payload["rows"]) == 4
    assert preview_payload["rows"][0]["W1"] == 10

    marks_response = client.post(
        f"/api/session/{session_id}/marks",
        json={"marked_rows": [1, 3]},
    )
    assert marks_response.status_code == 200, marks_response.text
    assert marks_response.json()["markedRows"] == [1, 3]

    edits_response = client.post(
        f"/api/session/{session_id}/edits",
        json={"edits": [{"row_index": 0, "column": "W1", "value": "99"}]},
    )
    assert edits_response.status_code == 200, edits_response.text
    edited_preview = client.get(f"/api/session/{session_id}/data?offset=0&limit=2")
    assert edited_preview.status_code == 200, edited_preview.text
    assert edited_preview.json()["rows"][0]["W1"] == 99

    formula_response = client.post(
        f"/api/session/{session_id}/formula",
        json={"formula": "W1 + W2", "new_column_name": "sum_col"},
    )
    assert formula_response.status_code == 200, formula_response.text
    formula_payload = formula_response.json()
    assert "sum_col" in formula_payload["columns"]

    post_formula_preview = client.get(f"/api/session/{session_id}/data?offset=0&limit=2")
    assert post_formula_preview.status_code == 200, post_formula_preview.text
    assert post_formula_preview.json()["rows"][0]["sum_col"] == 111


def test_exec_python_contract_returns_plot_and_stdout():
    session = _upload_sample_session()
    response = client.post(
        "/api/exec-python",
        json={
            "sessionId": session["sessionId"],
            "code": "\n".join(
                [
                    "import matplotlib.pyplot as plt",
                    "print(int(df['W1'].sum()))",
                    "plt.figure()",
                    "df[['W1','W2']].plot()",
                    "plt.tight_layout()",
                    "plt.savefig('plot.png')",
                ]
            ),
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["success"] is True
    assert payload["output"].strip().endswith("100")
    assert payload["plotData"].startswith("data:image/png;base64,")


def test_doe_wizard_endpoints_accept_numeric_levels_and_return_analysis():
    recommend_response = client.post(
        "/doe/wizard/recommend",
        json={
            "goal": "optimize",
            "factors": 2,
            "budget": "medium",
            "skill_level": "beginner",
            "interactions": "yes",
            "nonlinearity": "yes",
            "run_budget": 8,
            "continuous": True,
            "noise": "low",
        },
    )
    assert recommend_response.status_code == 200, recommend_response.text

    design_response = client.post(
        "/doe/wizard/design",
        json={
            "method": "full_factorial",
            "factors": [
                {"name": "temp", "type": "continuous", "levels": [10, 20]},
                {"name": "pressure", "type": "continuous", "levels": [1, 2]},
            ],
        },
    )
    assert design_response.status_code == 200, design_response.text
    design_payload = design_response.json()
    assert len(design_payload["matrix"]) >= 4

    csv_bytes = b"temp,pressure,yield\n10,1,50\n10,2,55\n20,1,60\n20,2,75\n"
    analyze_response = client.post(
        "/doe/wizard/analyze",
        data={
            "response_column": "yield",
            "factors_json": '[{"name":"temp","low":10,"high":20,"levels":[10,20]},{"name":"pressure","low":1,"high":2,"levels":[1,2]}]',
        },
        files={"results_file": ("doe_results.csv", BytesIO(csv_bytes), "text/csv")},
    )
    assert analyze_response.status_code == 200, analyze_response.text
    analysis_payload = analyze_response.json()["analysis"]
    assert analysis_payload["summary"]
    assert analysis_payload["anova"]
