from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from itertools import count

from flask import Flask, jsonify, request

app = Flask(__name__)

users = {}
user_ids = count(1)

categories = {}
category_ids = count(1)

records = {}
record_ids = count(1)


@app.route("/healthz/live", methods=["GET"])
def liveness_check():
    return jsonify({"status": "alive", "timestamp": datetime.now(UTC).isoformat()}), 200


@app.route("/healthz/ready", methods=["GET"])
def readiness_check():
    return jsonify(
        {
            "status": "ready",
            "database": "not_connected_yet",
            "timestamp": datetime.now(UTC).isoformat(),
        }
    ), 200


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
        return jsonify(
            {"error": "invalid_request", "message": "Name must be a non-empty string"}
        ), 400

    user_id = next(user_ids)

    user = {"id": user_id, "name": name.strip()}

    users[user_id] = user

    return jsonify(user), 201


@app.route("/user/<int:user_id>", methods=["DELETE"])
def delete_user(user_id):
    if user_id not in users:
        return jsonify({"error": "user_not_found"}), 404

    for record_id in list(records):
        if records[record_id]["user_id"] == user_id:
            del records[record_id]

    del users[user_id]

    return "", 204


@app.route("/category", methods=["GET"])
def get_categories():
    return jsonify(list(categories.values())), 200


@app.route("/category", methods=["POST"])
def create_category():
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({"error": "invalid_request"}), 400

    name = data.get("name")

    if not isinstance(name, str) or not name.strip():
        return jsonify(
            {"error": "invalid_request", "message": "Name must be a non-empty string"}
        ), 400

    category_id = next(category_ids)

    category = {"id": category_id, "name": name.strip()}

    categories[category_id] = category

    return jsonify(category), 201


@app.route("/category/<int:category_id>", methods=["DELETE"])
def delete_category(category_id):
    if category_id not in categories:
        return jsonify({"error": "category_not_found"}), 404

    for record_id in list(records):
        if records[record_id]["category_id"] == category_id:
            del records[record_id]

    del categories[category_id]

    return "", 204


@app.route("/record", methods=["POST"])
def create_record():
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({"error": "invalid_request"}), 400

    user_id = data.get("user_id")
    category_id = data.get("category_id")

    if type(user_id) is not int or type(category_id) is not int:
        return jsonify(
            {
                "error": "invalid_request",
                "message": "User and category IDs must be integers",
            }
        ), 400

    if user_id not in users:
        return jsonify({"error": "user_not_found"}), 404

    if category_id not in categories:
        return jsonify({"error": "category_not_found"}), 404

    try:
        amount = Decimal(str(data.get("amount")))

        if not amount.is_finite() or amount <= 0:
            raise ValueError

    except (InvalidOperation, ValueError):
        return jsonify(
            {
                "error": "invalid_request",
                "message": "Amount must be a positive decimal number",
            }
        ), 400

    record_id = next(record_ids)

    record = {
        "id": record_id,
        "user_id": user_id,
        "category_id": category_id,
        "created_at": datetime.now(UTC).isoformat(),
        "amount": amount,
    }

    records[record_id] = record

    return jsonify(record), 201


@app.route("/record/<int:record_id>", methods=["GET"])
def get_record(record_id):
    if record_id not in records:
        return jsonify({"error": "record_not_found"}), 404

    return jsonify(records[record_id]), 200


@app.route("/record/<int:record_id>", methods=["DELETE"])
def delete_record(record_id):
    if record_id not in records:
        return jsonify({"error": "record_not_found"}), 404

    del records[record_id]

    return "", 204


@app.route("/record", methods=["GET"])
def filter_records():
    user_id = request.args.get("user_id")
    category_id = request.args.get("category_id")

    if user_id is None and category_id is None:
        return jsonify(
            {
                "error": "invalid_request",
                "message": (
                    "At least one query parameter ('user_id' or "
                    "'category_id') is required for filtration"
                ),
            }
        ), 400

    try:
        if user_id is not None:
            user_id = int(user_id)
            if user_id <= 0:
                raise ValueError

        if category_id is not None:
            category_id = int(category_id)
            if category_id <= 0:
                raise ValueError

    except ValueError:
        return jsonify(
            {
                "error": "invalid_request",
                "message": "Filter parameters must be positive integers",
            }
        ), 400

    result = list(records.values())

    if user_id is not None:
        result = [record for record in result if record["user_id"] == user_id]

    if category_id is not None:
        result = [record for record in result if record["category_id"] == category_id]

    return jsonify(result), 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
