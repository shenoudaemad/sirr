"""Turn an HTML page into a document record. Pure text extraction, no JS."""
import re
from html.parser import HTMLParser

SKIP_TAGS = {"script", "style", "noscript", "template", "svg"}

PAYMENT_FIELDS = ("card", "cc-", "ccnumber", "cvv", "cvc", "expiry", "exp-", "iban",
                  "wallet", "billing", "pay-", "payment", "amount")
LOGIN_FIELDS = ("password", "passwd", "passcode", "otp", "2fa", "totp", "token")
PAYMENT_ACTIONS = ("pay", "checkout", "cart", "purchase", "order", "billing", "wallet")
LOGIN_ACTIONS = ("login", "signin", "sign-in", "sign_in", "auth", "session", "register", "signup")


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.description = ""
        self.parts = []
        self.links = []
        self.forms = []
        self.meta_robots = ""
        self.lang = ""
        self._skip = 0
        self._in_title = False
        self._form = None

    # -- parser hooks -------------------------------------------------
    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag in SKIP_TAGS:
            self._skip += 1
        elif tag == "title":
            self._in_title = True
        elif tag == "html":
            self.lang = a.get("lang", "")
        elif tag == "meta":
            name = (a.get("name") or a.get("property") or "").lower()
            if name in ("description", "og:description") and not self.description:
                self.description = (a.get("content") or "").strip()
            if name == "robots":
                self.meta_robots = (a.get("content") or "").lower()
        elif tag == "a" and a.get("href"):
            self.links.append(a["href"].strip())
        elif tag == "form":
            self._form = {"action": a.get("action", ""),
                          "method": (a.get("method") or "get").lower(),
                          "fields": []}
        elif tag in ("input", "select", "textarea") and self._form is not None:
            self._form["fields"].append(((a.get("type") or "").lower(),
                                         (a.get("name") or a.get("id") or "").lower()))
        elif tag in ("p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "section", "article"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS:
            if self._skip:
                self._skip -= 1
        elif tag == "title":
            self._in_title = False
        elif tag == "form" and self._form is not None:
            self.forms.append(self._form)
            self._form = None
        elif tag in ("p", "div", "li", "tr", "h1", "h2", "h3", "h4", "section", "article"):
            self.parts.append("\n")

    def handle_data(self, data):
        if self._skip:
            return
        if self._in_title:
            self.title += data
            return
        text = data.strip()
        if text:
            self.parts.append(text + " ")

    # -- results ------------------------------------------------------
    @property
    def text(self):
        raw = "".join(self.parts)
        raw = re.sub(r"[ \t\u00a0]+", " ", raw)
        raw = re.sub(r"\n\s*\n\s*\n+", "\n\n", raw)
        return raw.strip()

    def interactive(self):
        """Return a reason string if this page wants a payment or a login."""
        for form in self.forms:
            action = form["action"].lower()
            for ftype, fname in form["fields"]:
                if ftype == "password" or any(h in fname for h in LOGIN_FIELDS):
                    return "login form (%s)" % (action or "inline")
                if any(h in fname for h in PAYMENT_FIELDS):
                    return "payment form (%s)" % (action or "inline")
            if any(h in action for h in PAYMENT_ACTIONS):
                return "payment form (%s)" % action
            if any(h in action for h in LOGIN_ACTIONS):
                return "login form (%s)" % action
        return ""


def parse(html):
    page = Page()
    try:
        page.feed(html)
        page.close()
    except Exception:
        pass
    return page


def clean_title(page, url):
    title = re.sub(r"\s+", " ", page.title).strip()
    if not title:
        title = page.description.split(".")[0].strip()[:120]
    return title or url
