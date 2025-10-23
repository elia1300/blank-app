import streamlit as st
import requests
import json
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import re
from urllib.parse import urlparse, urljoin
from concurrent.futures import ThreadPoolExecutor
import time

# -- CONFIGURAZIONI E COSTANTI --
APIFY_TOKEN = "apify_api_zaLxhp3SGwvbD2KjOXf28cdXcxoZrq3DmAZo"
ACTOR_ID = "nwua9Gu5YrADL7ZDj"
TIMEOUT = 10
MAX_THREADS = 10
EMAIL_REGEX = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
IGNORE_PATTERNS = [
    r"user@", r"example@", r"@3x\.png", r"@bytedance\.com", r"@godaddy\.com", r"@booking\.com"
]
SUBPAGES = ["contact", "contacts", "contatti", "info", "about"]

def pulisci_email(email):
    email = email.strip()
    for pat in IGNORE_PATTERNS:
        if re.search(pat, email, re.IGNORECASE):
            return None
    return email

def get_hotels_from_city(city_name, max_items=200):
    actor_input = {
        "includeWebResults": False,
        "language": "it",
        "locationQuery": city_name,
        "maxCrawledPlacesPerSearch": max_items,
        "maxImages": 0,
        "maximumLeadsEnrichmentRecords": 0,
        "scrapeContacts": False,
        "scrapeDirectories": False,
        "scrapeImageAuthors": False,
        "scrapePlaceDetailPage": False,
        "scrapeReviewsPersonalData": True,
        "scrapeTableReservationProvider": False,
        "searchStringsArray": ["hotel", "b&b", "apartments"],
        "skipClosedPlaces": True,
        "website": "withWebsite"
    }
    headers = {"Authorization": f"Bearer {APIFY_TOKEN}", "Content-Type": "application/json"}
    run = requests.post(f"https://api.apify.com/v2/acts/{ACTOR_ID}/runs", json=actor_input, headers=headers)
    if run.status_code != 201:
        st.error(f"Errore avvio actor: {run.text}")
        return []
    run_id = run.json()["data"]["id"]
    while True:
        status = requests.get(f"https://api.apify.com/v2/actor-runs/{run_id}", headers=headers).json()["data"]
        if status["status"] == "SUCCEEDED":
            dataset_id = status["defaultDatasetId"]
            break
        elif status["status"] == "FAILED":
            st.error("Esecuzione actor fallita")
            return []
        time.sleep(8)
    hotels = requests.get(f"https://api.apify.com/v2/datasets/{dataset_id}/items", headers=headers).json()
    return hotels

def estrai_email_da_testo(testo):
    emails_raw = re.findall(EMAIL_REGEX, testo)
    filtered = []
    for e in emails_raw:
        e_clean = pulisci_email(e)
        if e_clean and e_clean.lower() not in [x.lower() for x in filtered]:
            filtered.append(e_clean)
    return filtered

def estrai_email_da_sito(url):
    found = set()
    parsed = urlparse(url)
    base = f"{parsed.scheme}://{parsed.netloc}"
    for u in [url] + [urljoin(base, s) for s in SUBPAGES]:
        try:
            r = requests.get(u, timeout=TIMEOUT, headers={"User-Agent": "Mozilla/5.0"})
            if r.ok:
                found.update(estrai_email_da_testo(r.text))
        except:
            continue
    return sorted(found)

def process_hotel(h):
    name = h.get("title") or h.get("name", "")
    site = h.get("website") or h.get("url", "")
    emails = []
    if site:
        emails = estrai_email_da_sito(site)
    return {"name": name, "website": site, "emails": emails}

def invia_email(subject, body, from_email, to_email, password):
    try:
        msg = MIMEMultipart()
        msg["From"] = from_email
        msg["To"] = to_email
        msg["Subject"] = subject
        msg.attach(MIMEText(body, "plain"))
        server = smtplib.SMTP("smtp.gmail.com", 587)
        server.starttls()
        server.login(from_email, password)
        server.sendmail(from_email, to_email, msg.as_string())
        server.quit()
        return True, f"Email inviata a {to_email}"
    except Exception as e:
        return False, f"Errore invio a {to_email}: {e}"

# --- Streamlit GUI ---
st.set_page_config(page_title="Hotel Scraper & Email Sender", layout="wide")
st.title("Hotel Scraper & Email Sender")

tab1, tab2 = st.tabs(["Scraping Hotel", "Invio Email"])

with tab1:
    st.header("Estrai hotel e email da Apify")
    city = st.text_input("Città")
    max_hotels = st.number_input("Max hotel", min_value=1, max_value=500, value=30, step=1)
    do_scrape = st.button("Avvia scraping")
    if do_scrape and city:
        with st.spinner("Scraping in corso, attendere..."):
            hotels = get_hotels_from_city(city, int(max_hotels))
            if hotels:
                st.success(f"Trovati {len(hotels)} hotel, inizio estrazione email...")
                with st.spinner("Estrazione email dai siti hotel..."):
                    results = []
                    for h in hotels:
                        results.append(process_hotel(h))
                st.success(f"Completato! Trovati {sum(len(h['emails']) for h in results)} indirizzi email totali.")
                st.download_button("Scarica risultati.json", json.dumps(results, indent=2, ensure_ascii=False), 'risultati.json')
                st.write(results)
            else:
                st.warning("Nessun hotel trovato o errore.")

with tab2:
    st.header("Invio email multiplo")
    uploaded_file = st.file_uploader("Carica file risultati.json", type="json")
    subject = st.text_input("Oggetto email")
    body = st.text_area("Testo email (usa {email} per personalizzare)")
    from_email = st.text_input("Tua email (Gmail, consigliata)")
    password = st.text_input("Password/App Password", type="password")
    do_send = st.button("Invia email a tutti")
    if do_send and uploaded_file and subject and body and from_email and password:
        dati = json.load(uploaded_file)
        success, fail = 0, 0
        progress = st.progress(0)
        report = ""
        total = sum(len(h.get("emails", [])) for h in dati)
        sent = 0
        for hotel in dati:
            for email in hotel.get("emails", []):
                body_filled = body.format(email=email)
                ok, msg = invia_email(subject, body_filled, from_email, email, password)
                report += msg + "\n"
                sent += 1
                if ok:
                    success += 1
                else:
                    fail += 1
                progress.progress(sent/total)
        st.text_area("Report invio", value=report, height=200)
        st.success(f"Inviate {success} email, fallite {fail}.")
