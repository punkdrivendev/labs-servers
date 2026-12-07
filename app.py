from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

from flask import Flask, jsonify, request
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from database import SessionLocal, engine
from models import Category, Record, User

app = Flask(__name__)


def error_response(code, message, status):
    return jsonify({"error": code, "message": message}), status


def invalid_request(message):
    return error_response("invalid_request", message, 400)


def serialize_user(user):
    return {"id": user.id, "name": user.name}


def serialize_category(category):
    return {"id": category.id, "name": category.name}


def serialize_record(record):
    return {
        "id": record.id,
        "user_id": record.user_id,
        "category_id": record.category_id,
        "created_at": record.created_at.astimezone(UTC).isoformat(),
        "amount": str(record.amount),
    }


@app.get("/healthz/live")
def liveness_check():
    return jsonify({"status": "alive", "timestamp": datetime.now(UTC).isoformat()})


@app.get("/healthz/ready")
def readiness_check():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        return jsonify(
            {
                "status": "not_ready",
                "database": "disconnected",
                "timestamp": datetime.now(UTC).isoformat(),
            }
        ), 503

    return jsonify(
        {
            "status": "ready",
            "database": "connected",
            "timestamp": datetime.now(UTC).isoformat(),
        }
    ), 200


@app.get("/users")
def list_users():
    with SessionLocal() as session:
        users = session.scalars(select(User).order_by(User.id)).all()
        return jsonify([serialize_user(user) for user in users]), 200


@app.get("/user/<int:user_id>")
def get_user(user_id):
    with SessionLocal() as session:
        user = session.get(User, user_id)
        if user is None:
            return error_response("user_not_found", "User not found", 404)
        return jsonify(serialize_user(user)), 200


@app.post("/user")
def create_user():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return invalid_request("JSON object is required")
    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        return invalid_request("Name must be a non-empty string")

    with SessionLocal() as session:
        user = User(name=name.strip())
        session.add(user)
        session.commit()
        return jsonify(serialize_user(user)), 201


@app.delete("/user/<int:user_id>")
def delete_user(user_id):
    with SessionLocal() as session:
        user = session.get(User, user_id)
        if user is None:
            return error_response("user_not_found", "User not found", 404)
        session.delete(user)
        session.commit()
        return "", 204


@app.get("/category")
def list_categories():
    with SessionLocal() as session:
        categories = session.scalars(select(Category).order_by(Category.id)).all()
        return jsonify([serialize_category(category) for category in categories]), 200


@app.post("/category")
def create_category():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return invalid_request("JSON object is required")
    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        return invalid_request("Name must be a non-empty string")

    with SessionLocal() as session:
        category = Category(name=name.strip())
        session.add(category)
        session.commit()
        return jsonify(serialize_category(category)), 201


@app.delete("/category/<int:category_id>")
def delete_category(category_id):
    with SessionLocal() as session:
        category = session.get(Category, category_id)
        if category is None:
            return error_response("category_not_found", "Category not found", 404)
        session.delete(category)
        session.commit()
        return "", 204


@app.post("/record")
def create_record():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return invalid_request("JSON object is required")

    user_id = data.get("user_id")
    category_id = data.get("category_id")
    if type(user_id) is not int or type(category_id) is not int:
        return invalid_request("User ID and category ID must be integers")

    with SessionLocal() as session:
        if session.get(User, user_id) is None:
            return error_response("user_not_found", "User not found", 404)
        if session.get(Category, category_id) is None:
            return error_response("category_not_found", "Category not found", 404)

        try:
            amount = Decimal(str(data.get("amount")))
            if not amount.is_finite() or amount <= 0:
                raise ValueError
        except (InvalidOperation, ValueError):
            return invalid_request("Amount must be a positive decimal number")

        record = Record(user_id=user_id, category_id=category_id, amount=amount)
        session.add(record)
        session.commit()
        return jsonify(serialize_record(record)), 201


@app.get("/record/<int:record_id>")
def get_record(record_id):
    with SessionLocal() as session:
        record = session.get(Record, record_id)
        if record is None:
            return error_response("record_not_found", "Record not found", 404)
        return jsonify(serialize_record(record)), 200


@app.delete("/record/<int:record_id>")
def delete_record(record_id):
    with SessionLocal() as session:
        record = session.get(Record, record_id)
        if record is None:
            return error_response("record_not_found", "Record not found", 404)
        session.delete(record)
        session.commit()
        return "", 204


@app.get("/record")
def filter_records():
    user_id = request.args.get("user_id")
    category_id = request.args.get("category_id")

    if user_id is None and category_id is None:
        return invalid_request(
            "At least one query parameter ('user_id' or 'category_id') "
            "is required for filtration"
        )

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
        return invalid_request("Filter parameters must be positive integers")

    query = select(Record).order_by(Record.id)
    if user_id is not None:
        query = query.where(Record.user_id == user_id)
    if category_id is not None:
        query = query.where(Record.category_id == category_id)

    with SessionLocal() as session:
        records = session.scalars(query).all()
        return jsonify([serialize_record(record) for record in records]), 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
