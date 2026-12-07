
from datetime import UTC, datetime

from itertools import count

from flask import Flask, jsonify, request

app = Flask(__name__)

users = {}
user_ids = count(1)

@app.route("/healthz/live", methods=["GET"])
def liveness_check():
    return jsonify({
        "status": "alive",
        "timestamp": datetime.now(UTC).isoformat()
    }), 200


@app.route("/healthz/ready", methods=["GET"])
def readiness_check():
    return jsonify({
        "status": "ready",
        "database": "not_connected_yet",
        "timestamp": datetime.now(UTC).isoformat()
    }), 200


@app.route("/users", methods=["GET"])
def get_users():
    return jsonify(list(users.values())), 200


@app.route("/user/<int:user_id>", methods=["GET"])
def get_user(user_id):
    if user_id not in users:
        return jsonify({"error": "user_not_found"}), 404

    return jsonify(users[user_id]), 200


@app.route("/user", methods=["POST"])
def create_user():
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({"error": "invalid_request"}), 400

    name = data.get("name")

    if not isinstance(name, str) or not name.strip():
        return jsonify({
            "error": "invalid_request",
            "message": "Name must be a non-empty string"
        }), 400

    user_id = next(user_ids)

    user = {
        "id": user_id,
        "name": name.strip()
    }

    users[user_id] = user

    return jsonify(user), 201


@app.route("/user/<int:user_id>", methods=["DELETE"])
def delete_user(user_id):
    if user_id not in users:
        return jsonify({"error": "user_not_found"}), 404

    del users[user_id]

    return "", 204

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
