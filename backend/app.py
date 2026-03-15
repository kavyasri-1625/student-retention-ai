from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
import os
import traceback
import io
from pymongo import MongoClient
import certifi
import pandas as pd

from model import train_models, predict_student, MODEL_PATH

app = Flask(__name__)
app.secret_key = "student_retention_secret_2024"
CORS(app)

FRONTEND = os.path.join(os.path.dirname(__file__), "..", "frontend")

MONGO_URI = "mongodb+srv://chegireddypravallikareddy_db_user:oNPMKXqIlCAlOchI@cluster0.3kcpk2h.mongodb.net/?appName=Cluster0"

client = MongoClient(MONGO_URI, tlsCAFile=certifi.where())
db = client["student_retention"]

students_col = db["students"]
admins_col = db["admins"]


def serialize(doc):
    doc = dict(doc)
    doc["_id"] = str(doc["_id"])
    doc["id"] = doc.get("student_id", doc["_id"])
    return doc


def enrich(s):
    sc = dict(s)
    sc.pop("password", None)

    features = {
        k: v
        for k, v in sc.items()
        if k not in ("id", "student_id", "name", "email", "_id", "role")
    }

    try:
        pred = predict_student(features)
        sc.update(pred)
    except Exception:
        sc.update(
            {
                "risk_level": "Unknown",
                "dropout_probability": 0,
                "recommendations": [],
                "explanation": [],
                "warnings": [],
            }
        )

    return sc


def next_student_id():
    last = students_col.find_one(sort=[("student_id", -1)])
    return (last["student_id"] + 1) if last else 1


@app.route("/")
def index():
    return send_from_directory(FRONTEND, "index.html")


@app.route("/<path:filename>")
def static_files(filename):
    return send_from_directory(FRONTEND, filename)


@app.route("/api/admin/register", methods=["POST"])
def admin_register():

    if admins_col.count_documents({}) > 0:
        return jsonify(
            {"status": "error", "message": "Admin already registered"}
        ), 403

    data = request.get_json()

    username = data.get("username", "").strip()
    password = data.get("password", "").strip()
    name = data.get("name", "").strip()

    if not username or not password or not name:
        return jsonify({"status": "error", "message": "All fields required"}), 400

    admins_col.insert_one(
        {"username": username, "password": password, "name": name, "role": "admin"}
    )

    return jsonify({"status": "success", "message": "Admin created"})


@app.route("/api/admin/exists", methods=["GET"])
def admin_exists():
    return jsonify({"exists": admins_col.count_documents({}) > 0})


@app.route("/api/login", methods=["POST"])
def login():

    data = request.get_json()

    username = data.get("username", "").strip()
    password = data.get("password", "").strip()
    role = data.get("role", "student")

    if role == "admin":

        admin = admins_col.find_one({"username": username, "password": password})

        if admin:
            return jsonify(
                {"status": "success", "role": "admin", "name": admin.get("name")}
            )

        return jsonify({"status": "error", "message": "Invalid admin credentials"}), 401

    student = students_col.find_one({"email": username, "password": password})

    if student:

        enriched = enrich(serialize(student))

        resp = {
            "status": "success",
            "role": "student",
            "id": student["student_id"],
            "name": student["name"],
        }

        if enriched.get("risk_level") == "High":

            resp["warning"] = "Your academic performance is very low"
            resp["explanation"] = enriched.get("explanation", [])

        return jsonify(resp)

    return jsonify({"status": "error", "message": "Invalid credentials"}), 401


@app.route("/api/signup", methods=["POST"])
def signup():

    data = request.get_json()

    name = data.get("name", "").strip()
    email = data.get("email", "").strip().lower()
    password = data.get("password", "").strip()

    if not name or not email or not password:
        return jsonify({"status": "error", "message": "All fields required"}), 400

    if students_col.find_one({"email": email}):
        return jsonify({"status": "error", "message": "Email exists"}), 409

    sid = next_student_id()

    doc = {
        "student_id": sid,
        "name": name,
        "email": email,
        "password": password,
        "gpa": 0,
        "attendance": 0,
        "lms_logins": 0,
        "assignments_submitted": 0,
        "financial_aid": 0,
        "tuition_balance": 0,
        "part_time_job": 0,
        "age": 18,
        "gender": "M",
        "major": "Engineering",
        "year": 1,
        "prev_failures": 0,
        "extracurricular": 0,
        "mental_health_visits": 0,
        "distance_from_campus": 0,
    }

    students_col.insert_one(doc)

    return jsonify({"status": "success", "id": sid})


@app.route("/api/admin/students", methods=["GET"])
def get_students():

    students = list(students_col.find())

    result = [serialize(s) for s in students]

    return jsonify({"status": "success", "students": result})


@app.route("/api/admin/upload_csv", methods=["POST"])
def upload_csv():

    if "file" not in request.files:
        return jsonify({"status": "error", "message": "No file uploaded"}), 400

    file = request.files["file"]

    try:
        df = pd.read_csv(io.StringIO(file.stream.read().decode("utf-8")))
    except:
        return jsonify({"status": "error", "message": "Invalid CSV"}), 400

    required_fields = [
        "name",
        "email",
        "gpa",
        "attendance",
        "lms_logins",
        "assignments_submitted",
        "financial_aid",
        "tuition_balance",
        "part_time_job",
        "age",
        "gender",
        "major",
        "year",
        "prev_failures",
        "extracurricular",
        "mental_health_visits",
        "distance_from_campus",
    ]

    missing = [f for f in required_fields if f not in df.columns]

    if missing:
        return jsonify({"status": "error", "message": "Missing: " + ", ".join(missing)})

    imported = 0

    for _, row in df.iterrows():

        email = str(row["email"]).strip().lower()

        if students_col.find_one({"email": email}):
            continue

        doc = {f: row[f] for f in required_fields}

        doc["student_id"] = next_student_id()
        doc["password"] = "student123"

        students_col.insert_one(doc)

        imported += 1

    return jsonify({"status": "success", "imported": imported})


@app.route("/api/health")
def health():
    return jsonify({"status": "ok"})



if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)