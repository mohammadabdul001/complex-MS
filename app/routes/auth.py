from flask import Blueprint, render_template, request, redirect, url_for, flash, session, jsonify, current_app
from datetime import datetime
from auth_helpers import (
    hash_password, verify_password, login_user, logout_user, get_current_user,
    make_token, decode_token, require_login, rate_limited, audit,
    PERMISSIONS, ROLE_DEFAULTS, CONFIGURABLE_PERMISSIONS,
)
from database import query_one, query_all, execute, get_cursor
from config import Config
import re

auth_bp = Blueprint("auth", __name__)
PUBLIC_SIGNUP_ROLES = ("OWNER", "TENANT")


def _validate_email(email):
    return re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email or "")


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if get_current_user():
        return redirect(url_for("index"))
    if request.method == "POST":
        ip = request.headers.get("X-Forwarded-For", request.remote_addr)
        key = f"login:{ip}"
        if rate_limited(key, current_app.config["LOGIN_RATE_LIMIT_MAX"], current_app.config["LOGIN_RATE_LIMIT_WINDOW"]):
            flash("Too many login attempts. Try again later.", "danger")
            return render_template("auth/login.html"), 429
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        user = query_one("SELECT * FROM `user` WHERE email=%s AND deleted_at IS NULL", (email,))
        if not user or not verify_password(password, user["password_hash"]):
            # record failed attempt
            if user:
                execute("UPDATE `user` SET failed_login_attempts=failed_login_attempts+1, lock_until=CASE WHEN failed_login_attempts+1>=5 THEN DATE_ADD(NOW(), INTERVAL 30 MINUTE) ELSE lock_until END WHERE id=%s", (user["id"],), commit=True)
            audit("LOGIN_FAILED", "Auth", record_id=email, new="invalid credentials", )
            flash("Invalid email or password.", "danger")
            return render_template("auth/login.html"), 401
        if user["lock_until"] and user["lock_until"] > datetime.utcnow():
            flash("Account temporarily locked due to failed login attempts.", "danger")
            return render_template("auth/login.html"), 403
        if user["status"] == "SUSPENDED":
            flash("Account is suspended. Contact the manager.", "danger")
            return render_template("auth/login.html"), 403
        if user["status"] == "REJECTED":
            flash("Account registration was rejected. Contact the manager.", "danger")
            return render_template("auth/login.html"), 403
        if user["status"] == "PENDING":
            flash("Account is pending approval. Please wait for the manager to approve it.", "warning")
            return render_template("auth/login.html"), 403
        execute("UPDATE `user` SET failed_login_attempts=0, lock_until=NULL, last_login_at=NOW() WHERE id=%s", (user["id"],), commit=True)
        login_user(user)
        audit("LOGIN", "Auth", record_id=user["id"], new="logged in")
        flash("Welcome back, " + user["full_name"], "success")
        return redirect(url_for("index"))
    return render_template("auth/login.html")


@auth_bp.route("/signup", methods=["GET", "POST"])
def signup():
    if get_current_user():
        return redirect(url_for("index"))
    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        phone = (request.form.get("phone") or "").strip()
        role = request.form.get("role")
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm_password") or ""

        if role not in PUBLIC_SIGNUP_ROLES:
            flash("Invalid role. Manager accounts cannot be created via public signup.", "danger")
            return render_template("auth/signup.html", roles=PUBLIC_SIGNUP_ROLES)
        if not _validate_email(email):
            flash("Invalid email address.", "danger")
            return render_template("auth/signup.html", roles=PUBLIC_SIGNUP_ROLES)
        if query_one("SELECT id FROM `user` WHERE email=%s", (email,)):
            flash("Email already registered.", "danger")
            return render_template("auth/signup.html", roles=PUBLIC_SIGNUP_ROLES)
        if password != confirm:
            flash("Passwords do not match.", "danger")
            return render_template("auth/signup.html", roles=PUBLIC_SIGNUP_ROLES)
        if len(password) < current_app.config["MIN_PASSWORD_LENGTH"]:
            flash("Password too short.", "danger")
            return render_template("auth/signup.html", roles=PUBLIC_SIGNUP_ROLES)

        execute(
            "INSERT INTO `user` (id,email,phone,password_hash,full_name,role,status) VALUES (UUID(),%s,%s,%s,%s,%s,'PENDING')",
            (email, phone, hash_password(password), full_name, role),
            commit=True,
        )
        user = query_one("SELECT id FROM `user` WHERE email=%s", (email,))
        audit("ACCOUNT_CREATED", "Users", record_id=user["id"], new=f"{email}/{role}/PENDING")
        flash("Account created successfully. Pending manager approval.", "success")
        return redirect(url_for("auth.login"))
    return render_template("auth/signup.html", roles=PUBLIC_SIGNUP_ROLES)


@auth_bp.route("/setup", methods=["GET", "POST"])
def setup():
    """One-time secure Manager setup."""
    existing = query_one("SELECT id FROM `user` WHERE role='MANAGER' LIMIT 1")
    if existing:
        flash("Manager account already exists.", "info")
        return redirect(url_for("auth.login"))
    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        phone = (request.form.get("phone") or "").strip()
        password = request.form.get("password") or ""
        if not _validate_email(email):
            flash("Invalid email address.", "danger")
            return render_template("auth/setup.html")
        if query_one("SELECT id FROM `user` WHERE email=%s", (email,)):
            flash("Email already registered.", "danger")
            return render_template("auth/setup.html")
        if len(password) < current_app.config["MIN_PASSWORD_LENGTH"]:
            flash("Password too short.", "danger")
            return render_template("auth/setup.html")
        execute(
            "INSERT INTO `user` (id,email,phone,password_hash,full_name,role,status,email_verified) VALUES (UUID(),%s,%s,%s,%s,'MANAGER','ACTIVE',1)",
            (email, phone, hash_password(password), full_name),
            commit=True,
        )
        user = query_one("SELECT * FROM `user` WHERE email=%s", (email,))
        audit("MANAGER_SETUP", "System", record_id=user["id"], new="Manager created")
        login_user(user)
        flash("Manager account created. You now oversee the complex.", "success")
        return redirect(url_for("manager.dashboard"))
    return render_template("auth/setup.html")


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        user = query_one("SELECT id FROM `user` WHERE email=%s AND deleted_at IS NULL", (email,))
        # always respond generically to prevent enumeration
        if user:
            token = make_token({"sub": user["id"], "type": "pwd_reset"}, current_app.config["TOKEN_EXPIRY_MINUTES"] * 60)
            execute("UPDATE `user` SET password_reset_token=%s, password_reset_expires=DATE_ADD(NOW(), INTERVAL %s MINUTE) WHERE id=%s",
                    (token, current_app.config["TOKEN_EXPIRY_MINUTES"], user["id"]), commit=True)
            audit("PASSWORD_RESET_REQUESTED", "Auth", record_id=user["id"], new=email)
        flash("If an account exists for that email, the password reset request has been accepted.", "info")
        return redirect(url_for("auth.login"))
    return render_template("auth/forgot_password.html")


@auth_bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    user = query_one("SELECT id FROM `user` WHERE password_reset_token=%s AND password_reset_expires > NOW()", (token,))
    if not user:
        flash("Invalid or expired reset token.", "danger")
        return redirect(url_for("auth.login"))
    if request.method == "POST":
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm_password") or ""
        if password != confirm:
            flash("Passwords do not match.", "danger")
            return render_template("auth/reset_password.html", token=token)
        if len(password) < current_app.config["MIN_PASSWORD_LENGTH"]:
            flash("Password too short.", "danger")
            return render_template("auth/reset_password.html", token=token)
        execute("UPDATE `user` SET password_hash=%s, password_reset_token=NULL, password_reset_expires=NULL WHERE id=%s",
                (hash_password(password), user["id"]), commit=True)
        audit("PASSWORD_RESET_COMPLETED", "Auth", record_id=user["id"])
        flash("Password reset successful. Please log in.", "success")
        return redirect(url_for("auth.login"))
    return render_template("auth/reset_password.html", token=token)


@auth_bp.route("/logout")
@require_login
def logout():
    u = get_current_user()
    audit("LOGOUT", "Auth", record_id=u["id"])
    logout_user()
    flash("Logged out.", "info")
    return redirect(url_for("auth.login"))
