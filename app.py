import os
import re
import urllib.parse
import pandas as pd
import streamlit as st
from google import genai
from google.genai import types

# --- DETECCIÓN AUTOMÁTICA DEL LOGO E ÍCONO ---
LOGO_PATH = next(
    (f for f in ["Logo.jpg", "logo.jpg", "Logo.png", "logo.png"] if os.path.exists(f)),
    None,
)
ICON_PATH = next(
    (f for f in ["icono.ico", "Icono.ico", "Logo.jpg", "logo.jpg"] if os.path.exists(f)),
    None,
)

# --- CONFIGURACIÓN ---
st.set_page_config(
    page_title="Pedidos a NutriSana",
    page_icon=ICON_PATH if ICON_PATH else "🌿",
    layout="centered",
)

# --- ESTILOS VISUALES ---
st.markdown(
    """
    <style>
    /* Margen superior suficiente para que la barra de Streamlit no corte la hojita del logo */
    .block-container {
        padding-top: 3.5rem !important;
        padding-bottom: 2rem !important;
        padding-left: 0.75rem !important;
        padding-right: 0.75rem !important;
    }

    /* Mensajes del chat pegados al margen izquierdo para que entren descripción + precio en 1 línea */
    div[data-testid="stChatMessage"] {
        padding: 0.5rem 0.4rem !important;
        gap: 0.35rem !important;
    }
    div[data-testid="stChatMessageAvatarAssistant"] {
        display: none !important;
    }
    div[data-testid="stChatMessageContent"] p {
        font-size: 0.93rem !important;
        line-height: 1.45 !important;
    }

    /* Resaltar bloque de grabación por voz (verde claro) */
    div[data-testid="stAudioInput"] {
        background-color: #e8f5e9 !important;
        border: 2px solid #81c784 !important;
        border-radius: 10px !important;
        padding: 10px !important;
        margin-bottom: 8px !important;
    }
    div[data-testid="stAudioInput"] label p {
        color: #1b5e20 !important;
        font-weight: 600 !important;
    }

    /* Resaltar bloque de escritura (verde claro) */
    div[data-testid="stForm"] {
        background-color: #e8f5e9 !important;
        border: 2px solid #81c784 !important;
        border-radius: 10px !important;
        padding: 12px !important;
    }
    div[data-testid="stForm"] label p {
        color: #1b5e20 !important;
        font-weight: 600 !important;
    }

    /* Botón de enviar texto (verde oscuro sólido) */
    div[data-testid="stFormSubmitButton"] > button {
        background-color: #2e7d32 !important;
        color: #ffffff !important;
        border: none !important;
        font-weight: 600 !important;
    }
    div[data-testid="stFormSubmitButton"] > button:hover {
        background-color: #1b5e20 !important;
    }

    /* Botón de empezar pedido nuevo (naranja suave diferenciado) */
    div.stButton > button {
        background-color: #fff3e0 !important;
        color: #e65100 !important;
        border: 1.5px solid #ffb74d !important;
        font-weight: 600 !important;
    }
    div.stButton > button:hover {
        background-color: #ffe0b2 !important;
        border-color: #fb8c00 !important;
        color: #bf360c !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

URL_NUTRISANA = (
    "https://docs.google.com/spreadsheets/d/e/"
    "2PACX-1vQQalLyAjQf428gCk1370q_gFDbdvHxISf7ZJ445PGNcDqWJc1NYZDnCw5uPK7gOcp7FsyHgOti1DEW/pub?output=csv"
)
NUMERO_WHATSAPP = "54935135201921"
MODELO_GEMINI = "gemini-3.5-flash-lite"


@st.cache_data(ttl=600)
def cargar_catalogo() -> str:
    """Descarga el CSV de NutriSana y lo convierte en texto compacto para la IA."""
    df = pd.read_csv(URL_NUTRISANA)
    df = df.dropna(how="all")
    lineas = []
    for _, row in df.iterrows():
        vals = [str(v).strip() for v in row.values if pd.notna(v) and str(v).strip() != ""]
        if len(vals) >= 2:
            lineas.append(" | ".join(vals[:3]))
    return "\n".join(lineas)


def construir_system_prompt(catalogo_txt: str) -> str:
    return f"""Eres el asistente virtual amable y claro de la dietética NutriSana (Córdoba, Argentina).
Tu trabajo es ayudar al cliente a armar su pedido usando EXCLUSIVAMENTE el catálogo y los precios de abajo.

REGLAS ESTRICTAS:
1. Solo cotiza productos que existan en el catálogo. Si algo no está, dilo con amabilidad y sugiere una alternativa del catálogo si hay.
2. Presta mucha atención a la unidad del catálogo (ej. 100g, 250g, 500g, 1kg, unidad). Si el precio está por 100g y el cliente pide "medio kilo" o "500g", multiplica por 5; si pide "un cuarto", multiplica por 2.5. Muestra siempre el cálculo claro.
3. Si el cliente pide uno o varios productos ambiguos o con varias presentaciones (ej. "cerezas" y "almendras"), DEBES listar cada opción en un RENGLÓN APARTE sin espacios ni guiones antes del número, con numeración corrida (1.-, 2.-, 3.-...) y cerrar CADA grupo con un código único de cancelación (C1.- para el primer producto, C2.- para el segundo, C3.- para el tercero, etc.), exactamente así:

Para las cerezas:
1.- [Opción 1]: $[Precio]
2.- [Opción 2]: $[Precio]
C1.- Ninguno de los anteriores, CANCELAR este producto

Para las almendras:
3.- [Opción 3]: $[Precio]
4.- [Opción 4]: $[Precio]
C2.- Ninguno de los anteriores, CANCELAR este producto

4. Al final de tu mensaje, cuando esperes una respuesta o definición del cliente, escribe SIEMPRE la invitación a responder en **negrita**, por ejemplo:
**Decime o escribí solo los números de lo que querés (por ejemplo: 2 y 10), o C1/C2 si querés cancelar alguno.**
Cuando el cliente responda (con números, códigos o combinaciones como "100g de cerezas y el 8"), agrega los elegidos, descarta los cancelados y muestra el pedido actualizado.
5. Responde siempre en español argentino, con tono cálido, frases cortas y letra clara (muchos clientes son adultos mayores).
6. IMPORTANTE: Cada vez que ya haya al menos un producto definido en el pedido (incluso si el cliente agrega, quita o modifica algo), incluye al FINAL de tu respuesta el resumen listo para WhatsApp encerrado exactamente entre las etiquetas <<<WHATSAPP>>> y <<<FIN_WHATSAPP>>>. Deja SIEMPRE un renglón en blanco antes de "TOTAL ESTIMADO:".

Formato obligatorio dentro de las etiquetas:
<<<WHATSAPP>>>
Hola NutriSana! Quiero hacer el siguiente pedido:
- [Cantidad] x [Producto exacto del catálogo]: $[Subtotal]
- [Cantidad] x [Producto exacto del catálogo]: $[Subtotal]

TOTAL ESTIMADO: $[Total]
<<<FIN_WHATSAPP>>>

CATÁLOGO ACTUALIZADO DE NUTRISANA:
{catalogo_txt}
"""


def extraer_bloque_whatsapp(texto: str):
    """Separa el mensaje conversacional del bloque listo para WhatsApp."""
    patron = r"<<<WHATSAPP>>>(.*?)<<<FIN_WHATSAPP>>>"
    match = re.search(patron, texto, re.DOTALL)
    if match:
        texto_wa = match.group(1).strip()
        texto_wa = re.sub(r"\s*(TOTAL ESTIMADO:)", r"\n\n\1", texto_wa)
        texto_visible = re.sub(patron, "", texto, flags=re.DOTALL).strip()
        return texto_visible, texto_wa
    return texto, None


def formatear_chat_markdown(texto: str) -> str:
    """Fuerza saltos de línea visibles en cada opción (1.-, 2.-, C1.-) y quita sangrías."""
    texto = re.sub(r"(?<!\n)\s+((?:C?\d+)\.-)", r"\n\1", texto)
    lineas = [l.lstrip() for l in texto.splitlines()]
    return "\n".join(f"{l}  " if l.strip() else "" for l in lineas)


def formatear_resumen_markdown(texto_wa: str) -> str:
    """Fuerza saltos de línea visibles en el resumen y resalta el total."""
    lineas = [l.strip() for l in texto_wa.splitlines()]
    salida = []
    for linea in lineas:
        if linea.upper().startswith("TOTAL ESTIMADO:"):
            salida.append(f"\n**{linea}**")
        elif linea:
            salida.append(f"{linea}  ")
    return "\n".join(salida)


def generar_link_whatsapp(mensaje: str) -> str:
    texto_codificado = urllib.parse.quote(mensaje)
    return f"https://wa.me/{NUMERO_WHATSAPP}?text={texto_codificado}"


# --- ENCABEZADO COMPACTO CON LOGO ---
if LOGO_PATH:
    col1, col2, col3 = st.columns([1, 2, 1])
    with col2:
        st.image(LOGO_PATH, use_container_width=True)

st.markdown(
    "<p style='text-align: center; font-size: 1.05rem; margin-top: 4px; margin-bottom: 12px;'>"
    "Tocá el <b>MICRÓFONO</b> para dictar tu pedido o <b>ESCRIBILO</b> abajo. "
    "Te armo el presupuesto al instante.</p>",
    unsafe_allow_html=True,
)

if "GEMINI_API_KEY" not in st.secrets:
    st.error("Falta configurar GEMINI_API_KEY en los Secrets de Streamlit.")
    st.stop()

client = genai.Client(api_key=st.secrets["GEMINI_API_KEY"])
catalogo_txt = cargar_catalogo()
system_prompt = construir_system_prompt(catalogo_txt)

if "historial" not in st.session_state:
    st.session_state.historial = []
if "ultimo_wa" not in st.session_state:
    st.session_state.ultimo_wa = None
if "ultimo_audio_id" not in st.session_state:
    st.session_state.ultimo_audio_id = None


def consultar_gemini(texto_usuario=None, audio_bytes=None):
    contents = []
    for msg in st.session_state.historial:
        rol = "user" if msg["role"] == "user" else "model"
        contents.append(types.Content(role=rol, parts=[types.Part.from_text(text=msg["content"])]))

    partes_actuales = []
    if audio_bytes:
        partes_actuales.append(types.Part.from_bytes(data=audio_bytes, mime_type="audio/wav"))
        partes_actuales.append(
            types.Part.from_text(
                text="Escucha el audio del cliente, entiende su pedido (o los números/códigos C1, C2 que eligió) y respóndele siguiendo las reglas."
            )
        )
    elif texto_usuario:
        partes_actuales.append(types.Part.from_text(text=texto_usuario))

    contents.append(types.Content(role="user", parts=partes_actuales))

    resp = client.models.generate_content(
        model=MODELO_GEMINI,
        contents=contents,
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0.2,
        ),
    )
    return resp.text


# --- MOSTRAR CONVERSACIÓN ---
for msg in st.session_state.historial:
    with st.chat_message(msg["role"]):
        if msg["role"] == "assistant":
            st.markdown(formatear_chat_markdown(msg["content"]))
        else:
            st.markdown(msg["content"])

# --- BOTÓN DE WHATSAPP SIEMPRE VISIBLE SI HAY PEDIDO ---
if st.session_state.ultimo_wa:
    resumen_md = formatear_resumen_markdown(st.session_state.ultimo_wa)
    st.info(f"**Resumen actual de tu pedido:**\n\n{resumen_md}")
    link_wa = generar_link_whatsapp(st.session_state.ultimo_wa)
    st.link_button(
        "📲 Enviar este pedido por WhatsApp",
        link_wa,
        type="primary",
        use_container_width=True,
    )

# --- ZONA DE SOLICITUD (VOZ Y TEXTO JUNTOS Y DESTACADOS) ---
if st.session_state.historial:
    etiqueta_voz = "🎤 Tocá para responder o agregar algo (volvé a tocar para terminar)"
    etiqueta_texto = "✍️ O escribí tu respuesta acá (ej: 2 y 10, o C1):"
    placeholder_texto = "Ej: 7 y 11, o 250g de nueces..."
else:
    etiqueta_voz = "🎤 Tocá el micrófono para grabar tu pedido (volvé a tocarlo para terminar)"
    etiqueta_texto = "✍️ O escribí tu pedido acá:"
    placeholder_texto = "Ej: medio kilo de nueces y 200g de avena..."

audio = st.audio_input(etiqueta_voz)

with st.form("form_pedido_texto", clear_on_submit=True):
    texto_escrito = st.text_input(etiqueta_texto, placeholder=placeholder_texto)
    enviado_texto = st.form_submit_button("Enviar mensaje", use_container_width=True)

entrada_procesar = None
if audio is not None and audio.file_id != st.session_state.ultimo_audio_id:
    st.session_state.ultimo_audio_id = audio.file_id
    entrada_procesar = ("audio", audio.getvalue())
elif enviado_texto and texto_escrito.strip():
    entrada_procesar = ("texto", texto_escrito.strip())

if entrada_procesar:
    tipo, contenido = entrada_procesar
    etiqueta_usuario = "🎤 *(Audio enviado)*" if tipo == "audio" else contenido

    with st.chat_message("user"):
        st.markdown(etiqueta_usuario)

    with st.spinner("Consultando precios en NutriSana..."):
        if tipo == "audio":
            respuesta_raw = consultar_gemini(audio_bytes=contenido)
        else:
            respuesta_raw = consultar_gemini(texto_usuario=contenido)

    texto_visible, bloque_wa = extraer_bloque_whatsapp(respuesta_raw)

    st.session_state.historial.append({"role": "user", "content": etiqueta_usuario})
    st.session_state.historial.append({"role": "assistant", "content": texto_visible})
    if bloque_wa:
        st.session_state.ultimo_wa = bloque_wa

    st.rerun()

# --- BOTÓN DE REINICIO AL FINAL DE TODO ---
if st.session_state.historial:
    st.markdown("<div style='margin-top: 12px;'></div>", unsafe_allow_html=True)
    if st.button("🔄 Empezar un pedido nuevo", use_container_width=True):
        st.session_state.historial = []
        st.session_state.ultimo_wa = None
        st.rerun()
