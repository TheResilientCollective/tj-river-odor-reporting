"""Bilingual SMS message templates (English / Spanish).

Usage:
    import messages
    text = messages.get("consent", "es")
    text = messages.get("location_request", "en", gps_url="https://...")
"""

_MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        # Sent before we know the user's language — kept bilingual
        "language_select": (
            "Hi! / ¡Hola!\n"
            "Reply 1 for English\n"
            "Responda 2 para español"
        ),
        "consent": (
            "TJ River Resilient Collective is collecting community odor reports "
            "for Imperial Beach. Your reports help track H2S events. "
            "Reply YES to participate or STOP to opt out. "
            "Msg&data rates may apply."
        ),
        "opted_out": "You're unsubscribed. Text JOIN to rejoin anytime.",
        "location_request": (
            "To share your location, tap this link (valid 15 min): {gps_url}\n"
            "Or text your nearest cross-street, e.g. 'Palm & 13th'."
        ),
        "location_not_found": (
            "Couldn't find that cross-street. Try again (e.g. 'Palm & 13th') "
            "or tap: {gps_url}"
        ),
        "location_stored": "Got your location. ",
        "strength": (
            "How strong is the odor?\n"
            "1=Barely noticeable  2=Mild  3=Moderate  4=Strong  5=Overwhelming"
        ),
        "setting": (
            "Where are you?\n"
            "1) Inside\n"
            "2) Outside near a street\n"
            "3) Outside in the valley/open area"
        ),
        "time": (
            "Is this happening NOW? "
            "If not, approximately when? (e.g. '2am', '11:30pm')"
        ),
        "group": "How many people are with you? (Reply SKIP to skip)",
        "thanks": (
            "Report recorded — thank you! Your data helps the community. "
            "Reply again if the odor changes."
        ),
        "repeat_prefix": "Got it — another report for tonight. ",
        "invalid": "Sorry, I didn't understand that. ",
    },
    "es": {
        # Same as en — this prompt is always bilingual
        "language_select": (
            "Hi! / ¡Hola!\n"
            "Reply 1 for English\n"
            "Responda 2 para español"
        ),
        "consent": (
            "TJ River Resilient Collective está recopilando reportes comunitarios "
            "de olores en Imperial Beach. Sus reportes ayudan a detectar eventos "
            "de H₂S. Responda SÍ para participar o STOP para cancelar. "
            "Se aplican tarifas de mensajes y datos."
        ),
        "opted_out": "Se canceló su suscripción. Envíe INICIO para volver.",
        "location_request": (
            "Para compartir su ubicación, toque este enlace (válido 15 min): {gps_url}\n"
            "O escriba la calle más cercana, p.ej. 'Palm y 13th'."
        ),
        "location_not_found": (
            "No encontré esa calle. Intente de nuevo (p.ej. 'Palm y 13th') "
            "o toque: {gps_url}"
        ),
        "location_stored": "Ubicación recibida. ",
        "strength": (
            "¿Qué tan fuerte es el olor?\n"
            "1=Apenas perceptible  2=Leve  3=Moderado  4=Fuerte  5=Insoportable"
        ),
        "setting": (
            "¿Dónde está usted?\n"
            "1) Adentro\n"
            "2) Afuera cerca de una calle\n"
            "3) Afuera en el valle/área abierta"
        ),
        "time": (
            "¿Está pasando AHORA? "
            "Si no, ¿aproximadamente a qué hora? (p.ej. '2am', '11:30pm')"
        ),
        "group": "¿Cuántas personas están con usted? (Responda OMITIR para saltar)",
        "thanks": (
            "Reporte registrado — ¡gracias! Sus datos ayudan a la comunidad. "
            "Responda de nuevo si el olor cambia."
        ),
        "repeat_prefix": "Entendido — otro reporte de esta noche. ",
        "invalid": "Lo siento, no entendí eso. ",
    },
}

_DEFAULT = "en"


def get(key: str, lang: str = _DEFAULT, **kwargs: object) -> str:
    """Return the message for key in lang, falling back to English."""
    lang_msgs = _MESSAGES.get(lang, _MESSAGES[_DEFAULT])
    template = lang_msgs.get(key) or _MESSAGES[_DEFAULT].get(key, key)
    return template.format(**kwargs) if kwargs else template
