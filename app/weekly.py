"""Local weekly setpoint schedule. No physical heating control."""
import json
import os
from pathlib import Path
from datetime import timedelta

PATH = Path.home()/".config"/"openheatingcontrol"/"weekly.json"
DAYS = ("Mo","Di","Mi","Do","Fr","Sa","So")

class Weekly:
    def __init__(self):
        self.enabled = False
        self.days = [[[360,23.0],[480,19.0],[960,23.0],[1320,18.0]] if i<5 else [[480,23.0],[1320,18.0]] for i in range(7)]
        try:
            data=json.loads(PATH.read_text())
            days=data["days"]
            if len(days)!=7 or any(not 1<=len(d)<=6 or len({p[0] for p in d})!=len(d) or any(type(m)!=int or not 0<=m<1440 or not 10<=t<=30 for m,t in d) for d in days):
                raise ValueError("Invalid schedule")
            self.days=[sorted(d) for d in days]
            self.enabled=data.get("enabled") is True
        except (OSError,ValueError,TypeError,KeyError):
            pass

    def save(self):
        PATH.parent.mkdir(parents=True,exist_ok=True)
        tmp=PATH.with_suffix(".tmp")
        with tmp.open("w") as f:
            json.dump({"enabled":self.enabled,"days":self.days},f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,PATH)

    def active(self, now):
        minute=now.hour*60+now.minute
        for offset in range(8):
            date=now.date()-timedelta(days=offset)
            for m,t in reversed(sorted(self.days[date.weekday()])):
                if offset or m<=minute:
                    return (date,m),t
        raise RuntimeError("Empty schedule")
