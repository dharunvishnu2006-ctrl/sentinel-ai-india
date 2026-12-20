from flask import Flask, jsonify

from src.db import V1_DB, connect
from src.queries import load

app = Flask(__name__)


@app.route("/status")
def status():
    conn = connect(V1_DB)
    cursor = conn.cursor()

    cursor.execute(load("v1_latest_alerts"))
    cloudshield = cursor.fetchone()

    cursor.execute(load("v1_latest_datasets"))
    autopilot = cursor.fetchone()
    conn.close()

    return jsonify(
        {
            "cloudshield": cloudshield[0] if cloudshield else 0,
            "autopilot": autopilot[0] if autopilot else 0,
        }
    )


if __name__ == "__main__":
    app.run(debug=False, port=5000)
