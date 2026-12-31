import os
import re
import urllib.parse
import pandas as pd
import streamlit as st
from google import genai
from google.genai import types

# --- CONFIGURACIÓN ---
LOGO_PATH = "logo.jpg"
st.set_page_config(
    page_title="Pedidos a NutriSana",
    page_icon=LOGO_PATH if os.path.exists(LOGO_PATH) else "🌿",
    layout="centered",
)

URL_NUTRISANA = (
    "https://docs.google.com/spreadsheets/d/e/"
    "2PACX-1vQQalLyAjQf428gCk1370q_gFDbdvHxISf7ZJ445PGNcDqWJc1NYZDnCw5uPK7gOcp7FsyHgOti1DEW/pub?output=csv"
)
NUMERO_WHATSAPP = "5493510000000"  # <-- Reemplazar por tu WhatsApp real (sin + ni espacios)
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
3. Si el cliente pide algo ambiguo o existen varias opciones similares (ej. "nueces" y hay varias variedades o pesos), DEBES listarlas numeradas exactamente con este formato y agregar siempre la opción 0 al final:
   1.- [Producto 1 y presentación]: $[Precio]
   2.- [Producto 2 y presentación]: $[Precio]
   3.- [Producto 3 y presentación]: $[Precio]
   0.- Ninguno de los anteriores, cancelar este producto
   Invita al cliente a decir o escribir simplemente el número elegido (ej: "decime o escribí solo el número"). Si responde un número (ej: "2" o "el 2"), agrega ese producto al pedido y muestra el pedido actualizado. Si responde "0" o "cero", cancela ese producto y continúa con el resto.
4. Responde siempre en español argentino, con tono cálido, frases cortas y letra clara (muchos clientes son adultos mayores).
5. IMPORTANTE: Cada vez que ya haya al menos un producto definido en el pedido (incluso si el cliente agrega, quita o modifica algo), incluye al FINAL de tu respuesta el resumen listo para WhatsApp encerrado exactamente entre las etiquetas <<<WHATSAPP>>> y <<<FIN_WHATSAPP>>>. Deja SIEMPRE un renglón en blanco antes de "TOTAL ESTIMADO:".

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
        # Asegura que TOTAL ESTIMADO siempre quede en renglón aparte al final
        texto_wa = re.sub(r"\s*(TOTAL ESTIMADO:)", r"\n\n\1", texto_wa)
        texto_visible = re.sub(patron, "", texto, flags=re.DOTALL).strip()
        return texto_visible, texto_wa
    return texto, None


def formatear_resumen_markdown(texto_wa: str) -> str:
    """Fuerza saltos de línea visibles en Streamlit Markdown y resalta el total."""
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


# --- ENCABEZADO CON LOGO ---
if os.path.exists(LOGO_PATH):
    col1, col2, col3 = st.columns([1, 2, 1])
    with col2:
        st.image(LOGO_PATH, use_container_width=True)

st.markdown("<h2 style='text-align: center; margin-top: 0;'>Pedidos a NutriSana</h2>", unsafe_allow_html=True)
st.write("Tocá el micrófono para **dictar tu pedido** o escribilo abajo. Te armo el presupuesto al instante.")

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
                text="Escucha el audio del cliente, entiende su pedido (o el número de opción que eligió) y respóndele siguiendo las reglas."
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

st.divider()

# --- ENTRADA POR VOZ Y TEXTO ---
audio = st.audio_input("🎤 Tocá acá para grabar tu pedido por voz")
texto_chat = st.chat_input("O escribí tu pedido acá (ej: medio kilo de nueces y 200g de avena)...")

entrada_procesar = None
if audio is not None and audio.file_id != st.session_state.ultimo_audio_id:
    st.session_state.ultimo_audio_id = audio.file_id
    entrada_procesar = ("audio", audio.getvalue())
elif texto_chat:
    entrada_procesar = ("texto", texto_chat)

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

# Botón para reiniciar pedido
if st.session_state.historial:
    if st.button("🔄 Empezar un pedido nuevo", use_container_width=True):
        st.session_state.historial = []
        st.session_state.ultimo_wa = None
        st.rerun()
