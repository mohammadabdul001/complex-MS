import os, uuid
from flask import Flask, g
from config import config
from database import get_cursor, init_db
import auth_helpers


def create_app(config_name="default"):
    app = Flask(__name__, static_folder="app/static", template_folder="app/templates")
    app.config.from_object(config[config_name])

    # ensure upload folder
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    # make helpers available in templates
    app.jinja_env.globals["get_current_user"] = auth_helpers.get_current_user
    app.jinja_env.globals["has_permission"] = auth_helpers.has_permission
    app.jinja_env.globals["get_user_permissions"] = auth_helpers.get_user_permissions
    app.jinja_env.globals["ROLE_DEFAULTS"] = auth_helpers.ROLE_DEFAULTS
    app.jinja_env.globals["CONFIGURABLE_PERMISSIONS"] = auth_helpers.CONFIGURABLE_PERMISSIONS
    app.jinja_env.globals["PERMISSIONS"] = auth_helpers.PERMISSIONS

    @app.before_request
    def load_user():
        g._user = None

    @app.context_processor
    def inject_user():
        return {"current_user": auth_helpers.get_current_user()}

    # register blueprints
    from app.routes.auth import auth_bp
    from app.routes.manager import manager_bp
    from app.routes.owner import owner_bp
    from app.routes.tenant import tenant_bp
    from app.routes.staff import staff_bp
    from app.routes.api import api_bp
    from app.routes.cctv import cctv_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(manager_bp, url_prefix="/manager")
    app.register_blueprint(owner_bp, url_prefix="/owner")
    app.register_blueprint(tenant_bp, url_prefix="/tenant")
    app.register_blueprint(staff_bp, url_prefix="/staff")
    app.register_blueprint(api_bp, url_prefix="/api")
    app.register_blueprint(cctv_bp)

    @app.route("/")
    def index():
        from flask import redirect, url_for
        u = auth_helpers.get_current_user()
        if not u:
            return redirect(url_for("auth.login"))
        return redirect(url_for(f"{u['role'].lower()}.dashboard"))

    @app.route("/unauthorized")
    def unauthorized():
        return "<h3>403 Unauthorized</h3><p>You do not have permission to access this resource.</p><a href='/'>Home</a>", 403

    @app.route("/health")
    def health():
        return {"status": "ok"}

    return app

if __name__ == "__main__":
    # Third-party package mtimes can trigger Werkzeug's watcher and interrupt local requests.
    create_app().run(host="127.0.0.1", port=5000, debug=True, use_reloader=False)
