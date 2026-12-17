from pathlib import Path
import os,sys
LOCAL=Path(os.environ.get("LOCALAPPDATA",Path.home()/"AppData/Local"))
DATA=LOCAL/"GeminiDelegate"
def profile2():
    return Path(os.environ.get("GEMINI_PROFILE_2",DATA/"Profile2"))
def command(role,*args):
    if getattr(sys,"frozen",False):
        return [sys.executable,role,*args]
    return [sys.executable,"-X","utf8",str(Path(__file__).with_name(role+".py")),*args]
