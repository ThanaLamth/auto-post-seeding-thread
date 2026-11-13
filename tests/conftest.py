import os
import tempfile

os.environ["KIMQ_LOG"] = os.path.join(tempfile.gettempdir(), "kimq-test.log")
os.environ.pop("TELEGRAM_BOT_TOKEN", None)
