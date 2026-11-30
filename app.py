from flask import Flask, request, Response

app = Flask(__name__)


@app.route("/")
def home():
    return "השרת פעיל"


@app.route("/yemot", methods=["GET", "POST"])
def yemot():
    # ימות המשיח שולחים פרמטרים כמו ApiPhone, ApiCallId, ApiExtension
    phone = request.values.get("ApiPhone", "לא ידוע")
    print("שיחה נכנסת ממספר:", phone, flush=True)

    # פקודות לימות: השמעת טקסט ואז ניתוק
    answer = "id_list_message=t-שלום, החיבור לשרת עובד&go_to_folder=hangup"
    return Response(answer, mimetype="text/plain; charset=utf-8")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=10000)
