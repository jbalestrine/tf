import os
from flask import Flask
from __init__ import register

app = Flask(__name__)
app.config["SECRET_KEY"] = "inspircdx-secret-key"

register(app)

@app.route("/")
def home():
    return render_template(
        "inspircdx.html",
        server="127.0.0.1:6667",
        nick="Masterchief",
        channel="#echo",
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 9101))
    app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False, threaded=True)
