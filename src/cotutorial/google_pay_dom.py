"""Read rendered row labels only. No account menus, message bodies or payment buttons."""

from __future__ import annotations

from urllib.parse import quote, urlsplit

PAY = "https://payments.google.com/gp/w/u/0/home/"
URLS = {
    "payments": PAY + "activity",
    "subscriptions": PAY + "subscriptionsandservices",
    "methods": PAY + "paymentmethods",
    "wallet": "https://wallet.google.com/wallet/u/0/transactions",
    "gmail": "https://mail.google.com/mail/u/0/#search/",
}
HOSTS = {"payments.google.com", "pay.google.com"}


def url_for(source: str, year: int) -> str:
    if source != "gmail":
        return URLS[source]
    query = (
        f"after:{year - 1}/12/31 before:{year + 1}/01/02 "
        "{subject:receipt subject:invoice subject:refund subject:faktura "
        "subject:pokwitowanie subject:subskrypcja subject:płatność subject:zwrot "
        "subject:abonament subject:zakup subject:payment subject:subscription}"
    )
    return URLS[source] + quote(query, safe="")


def allowed(url: str, source: str, *, frame: bool = False) -> bool:
    info = urlsplit(url)
    hosts = (
        HOSTS
        if source in ("payments", "subscriptions", "methods")
        else {urlsplit(URLS[source]).hostname}
    )
    if info.scheme != "https" or info.netloc not in hosts:
        return False
    if frame:
        return source != "gmail" and all(
            tail.split("/")[0] == "0" for tail in info.path.split("/u/")[1:]
        )
    if source == "gmail":
        return info.path.rstrip("/") == "/mail/u/0" and info.fragment.startswith(
            "search/"
        )
    return info.path.rstrip("/") == urlsplit(URLS[source]).path


IDENTITY = r"""() => {
 const labels = Array.from(document.querySelectorAll(
   'a[href*="accounts.google.com"][aria-label], [aria-label*="Google Account"], [aria-label*="Konto Google"]'
 )).filter(n => n.getClientRects().length).map(n => n.getAttribute("aria-label") || "");
 return [...new Set(labels.flatMap(t => t.toLowerCase().match(/[\w.+-]+@[\w.-]+\.[a-z]+/g) || []))];
}"""

# Run the origin test in the same JavaScript task as the DOM read.
SNAPSHOT = r"""({origin, source}) => {
 if (location.origin !== origin) return null;
 const visible = n => !!n.getClientRects().length && getComputedStyle(n).visibility !== "hidden";
 const main = document.querySelector('[role=main], main') || document.body;
 if (!main || (source==="gmail" && !document.querySelector('[role=main]'))) return null;
 const gmail = source === "gmail";
 const common = '[role=row], [role=listitem], tr, li, [data-transaction-id], [data-payment-id]';
 const selectors = {
   gmail: 'tr.zA, tr[data-legacy-thread-id], [role=row][data-thread-id]',
   payments: common + ', .transaction-row, [class*="transaction-item"], [class*="activity-row"]',
   wallet: common + ', [class*="transaction-row"], [class*="transaction-item"]',
   methods: '[data-instrument-id], [class*="instrument-card"], [class*="payment-method-card"], [role=listitem]',
   subscriptions: '[data-subscription-id], [class*="subscription-card"], [class*="subscription-row"], [role=listitem]'
 };
 const nodes = [...main.querySelectorAll(selectors[source])].filter(n =>
   visible(n) && !n.closest('nav,header,footer,[role=navigation]') &&
   !n.querySelector(selectors[source]) && !n.querySelector('[role=columnheader]'));
 const rows = [];
 for (const n of nodes) {
   let text = n.innerText.trim(), subjectText = "";
   let date = n.querySelector('time')?.dateTime || n.getAttribute('data-date') || "";
   let id = ['transaction-id','payment-id','instrument-id','subscription-id']
       .map(k => n.getAttribute('data-'+k)).find(Boolean) || "";
   if (gmail) {
     const subject = n.querySelector('.bog, [data-legacy-thread-id], [data-thread-id]');
     const thread = n.querySelector('[data-legacy-thread-id], [data-thread-id]') || n;
     id = thread.dataset.legacyThreadId || thread.dataset.threadId || "";
     date = n.querySelector('td.xW [title], [data-date][title], time[title]')?.title || date;
     const snippet = n.querySelector('.y2, [data-snippet]')?.innerText || "";
     subjectText = subject?.innerText || "";
     text = subjectText + " " + snippet;
   } else if (!date) {
     let group = n;
     for (let depth=0; group && depth<4 && !date; depth++,group=group.parentElement) {
       const h = group.previousElementSibling;
       if (h?.matches('h2,h3,h4,time,[role=heading]')) date = h.innerText;
     }
   }
   if (source==="methods" && !/visa|mastercard|amex|paypal|••|ending|kończ|bank/i.test(text)) continue;
   if (text.length && text.length <= 1200) rows.push({date,id,text,subject:subjectText});
   else rows.push({date:"",id:"",text:""});
 }
 const empty = !rows.length && /^(no (transactions|subscriptions|payment methods)( yet| found)?|no messages matched your search|brak (transakcji|subskrypcji|form płatności)|żadna wiadomość nie pasuje do wyszukiwania)[.!]?$/im.test(main.innerText);
 const end = !gmail && /^(no more transactions|end of (activity|transactions)|koniec (historii|listy)|brak dalszych transakcji)[.!]?$/im.test(main.innerText);
 const busy = !![...main.querySelectorAll('[aria-busy=true],[role=progressbar]')].find(visible);
 return {rows,empty,end,busy};
}"""

# The only enabled clicks are pagination controls. Never follow links embedded in mail.
ADVANCE = r"""({origin, source}) => {
 if (location.origin !== origin) return "blocked";
 const gmail = source==="gmail";
 const main = document.querySelector('[role=main], main') || document.body;
 const root = gmail ? document : main;
 const candidates = [...root.querySelectorAll('button,[role=button]')].filter(n => {
   if (!n.getClientRects().length || n.closest('tr,li,[role=listitem],[role=row],form,a,dialog')) return false;
   let name = (n.getAttribute('aria-label') || n.getAttribute('data-tooltip') || n.innerText || "").trim();
   return gmail ? /^(older|starsze)$/i.test(name)
     : /^(show more transactions|load more transactions|pokaż więcej transakcji|wczytaj więcej transakcji|show more|pokaż więcej)$/i.test(name);
 });
 if (candidates.length>1) return "blocked";
 if (candidates.length===1) {
   const n = candidates[0];
   if (n.disabled || n.getAttribute('aria-disabled')==='true') return "end";
   n.click();
   return "next";
 }
 if (gmail) return "unverified";
 let node = main.querySelector('[data-transaction-id],[role=listitem],li,[role=row],tr') || main;
 while (node && node.scrollHeight<=node.clientHeight+1) node=node.parentElement;
 if (!node || node===document.body) node=document.scrollingElement;
 const before=node.scrollTop;
 node.scrollBy(0, Math.max(100, node.clientHeight*0.8));
 return node.scrollTop>before ? "scroll" : "bottom";
}"""
