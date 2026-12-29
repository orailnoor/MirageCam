"""Answers questions such as "how many people came today?" from the visit log, without an AI model."""
import datetime
import re

from .brain import to_label
from .detector import LABELS

GROUPS = {"vehicle": ["bicycle", "bus", "car", "motorcycle", "truck"], "animal": ["bird", "cat", "cow", "dog", "horse", "sheep"],
          "pet": ["cat", "dog"]}
COLOURS = "black white red blue green yellow orange brown grey gray silver pink purple beige".split()
DAY = datetime.timedelta(days=1)
PARTS = {"morning": (5, 12), "afternoon": (12, 17), "evening": (17, 21), "tonight": (18, 30)}
ORDERS = re.compile(r"^(please )?(watch|alert|notify|stop|turn|switch|set|arm|disarm|let me know|"
                    r"(tell|inform|warn) me (when|if)|record|save)\b")


def period(text, now):
    """The time span a question is about: (start, end, words, was it stated)."""
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    found = re.search(r"\b(?:last|past) (\d{1,3}) (minute|hour|day)s?\b", text)
    if found:
        amount, unit = int(found[1]), found[2]
        return now - datetime.timedelta(**{unit + "s": amount}), now, f"in the last {amount} {unit}s", True
    if re.search(r"\b(last|past) hour\b", text):
        return now - datetime.timedelta(hours=1), now, "in the last hour", True
    if "last night" in text:
        return midnight - datetime.timedelta(hours=6), midnight + datetime.timedelta(hours=6), "last night", True
    if re.search(r"\bweek\b", text):
        return midnight - 6 * DAY, now, "in the last 7 days", True
    if re.search(r"\bmonth\b", text):
        return midnight - 29 * DAY, now, "in the last 30 days", True
    if re.search(r"\b(ever|so far|all time|in total)\b", text):
        return datetime.datetime.fromtimestamp(86400), now, "in the whole log", True
    base, words = (midnight - DAY, "yesterday") if "yesterday" in text else (midnight, "today")
    for name, (start, end) in PARTS.items():
        if re.search(rf"\b{name}\b", text):
            label = name if name == "tonight" else f"yesterday {name}" if words == "yesterday" else f"this {name}"
            return base + datetime.timedelta(hours=start), base + datetime.timedelta(hours=end), label, True
    return base, base + DAY, words, "yesterday" in text or "today" in text


def things(text):
    """Detector labels named in the question."""
    words, found = re.findall(r"[a-z]+", text), []
    for i, word in enumerate(words):
        group = GROUPS.get(word[:-1] if word.endswith("s") else word)
        label = to_label(" ".join(words[i:i + 2])) if i + 1 < len(words) else None
        for item in group or [label if label in LABELS and " " in label else to_label(word)]:
            if item and item not in found:
                found.append(item)
    return found


def clock(moment, now):
    when = datetime.datetime.fromtimestamp(moment)
    if when.date() == now.date():
        return when.strftime("%H:%M")
    if when.date() == (now - DAY).date():
        return when.strftime("yesterday %H:%M")
    return when.strftime("%d %b %H:%M")


def answer(text, store, now=None):
    """A reply, or None when this is not a question about the past."""
    now = now or datetime.datetime.now()
    text = " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())
    count = re.search(r"\b(how many|how much|count|number of)\b", text)
    when = re.search(r"\b(when|what time)\b", text)
    busy = re.search(r"\b(busy|busiest)\b", text)
    did = re.search(r"\b(did|was there|were there|has|have|had|was|were)\b", text)
    digest = re.search(r"\b(what happened|summary|summari[sz]e|report)\b", text)
    if ORDERS.match(text) or re.search(r"\b(right now|see now|do you see|can you see|currently)\b", text):
        return None
    labels = things(text)
    if not (count or busy or digest or ((when or did) and labels)):
        return None
    if count and not labels and not re.search(r"\b(visits?|visitors?|things?|objects?|events?|alerts?)\b", text):
        return None
    start, end, words, stated = period(text, now)
    if when and not busy and not stated:
        start, words = datetime.datetime.fromtimestamp(86400), "in the log"
    name = " or ".join(labels) or "anything"
    colour = next((c for c in COLOURS if re.search(rf"\b{c}\b", text)), None)
    if colour and labels:
        times = store.colour_times(labels, colour, start.timestamp(), end.timestamp())
        if not times:
            return f"No alert mentions a {colour} {name} {words}."
        return f"{len(times)} alert{'s' * (len(times) > 1)} mention{'s' * (len(times) == 1)} a {colour} {name} {words}. " \
               f"Latest: {clock(times[-1], now)}."
    rows = store.visits(labels, start.timestamp(), end.timestamp())
    if not rows:
        return f"No {name} {words}." if labels else f"Nothing was seen {words}."
    first, last = rows[0][0], rows[-1][0]
    if when and not busy:
        if re.search(r"\bfirst\b", text):
            return f"First {name} {words}: {clock(first, now)}."
        return f"Last {name} {words}: {clock(last, now)}."
    hours = {}
    for moment, _ in rows:
        hour = datetime.datetime.fromtimestamp(moment).hour
        hours[hour] = hours.get(hour, 0) + 1
    top = max(hours, key=hours.get)
    peak = f"Busiest hour: {top:02d}:00 to {(top + 1) % 24:02d}:00, {hours[top]} visit{'s' * (hours[top] > 1)}."
    if busy:
        return f"{peak} That is for {name} {words}."
    kinds = {}
    for _, label in rows:
        kinds[label] = kinds.get(label, 0) + 1
    listed = ", ".join(f"{k} {n}" for k, n in sorted(kinds.items(), key=lambda p: -p[1])[:8])
    total = f"{len(rows)} visit{'s' * (len(rows) > 1)} {words}"
    head = f"{total}: {listed}." if len(kinds) > 1 else f"{next(iter(kinds)).capitalize()}: {total}."
    span = f" First {clock(first, now)}, latest {clock(last, now)}." if len(rows) > 1 else f" At {clock(first, now)}."
    return head + span + (f" {peak}" if len(rows) >= 5 else "")
