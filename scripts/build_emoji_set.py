"""One-off: builds frontend/emoji/ (PNG per emoji + index.json) from Twemoji (CC-BY 4.0, see THIRD_PARTY_NOTICES.md).

Run on a developer machine with network; the studio itself never needs the network for emoji.
    .venv\\Scripts\\python.exe scripts/build_emoji_set.py
"""
import io
import json
import sys
import urllib.request
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from emoji_plate import cluster_key  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "frontend" / "emoji"
SIZE = 96
URL = "https://cdn.jsdelivr.net/gh/jdecked/twemoji@latest/assets/72x72/{}.png"

# emoji → search words (Ukrainian + Spanish/English), the popular ones for hook titles first
SET = [
    ("😳", "шок збентежений sonrojado flushed"), ("👀", "очі дивись ojos eyes"), ("📲", "телефон стрілка celular phone"),
    ("📵", "без телефону no phones"), ("🫢", "рот рукою ой tapa boca"), ("💔", "серце розбите traición corazón roto"),
    ("🚦", "світлофор semáforo"), ("😬", "незручно гримаса mueca"), ("😅", "піт нервовий sudor nervioso"),
    ("🫥", "пунктир зникає dotted"), ("😑", "байдуже sin expresión"), ("📢", "гучномовець megáfono"),
    ("🫠", "тане melting"), ("🤭", "хихикає risita"), ("🥶", "холодно frío"), ("😯", "здивований sorpresa"),
    ("😮", "відкритий рот boca abierta"), ("😱", "страх крик miedo"), ("🙄", "закотив очі rodar ojos"),
    ("🤨", "підозра sospecha"), ("😒", "незадоволений fastidio"), ("😤", "злість enojo"), ("😡", "лють rabia"),
    ("🤬", "лайка groserías"), ("😭", "плаче llorar"), ("😢", "сльоза lágrima"), ("😂", "сміх risa"),
    ("🤣", "регіт carcajada"), ("😍", "закоханий amor"), ("🥺", "прошу ternura"), ("😎", "круто cool"),
    ("🤡", "клоун payaso"), ("💀", "череп muerto"), ("🤫", "тихо silencio"), ("🤔", "думає pensando"),
    ("😈", "диявол diablo"), ("🥴", "п'яний mareado"), ("🤯", "вибух мозку mente explota"), ("😶", "без слів sin palabras"),
    ("😩", "втомлений cansado"), ("😞", "сумний triste"), ("😔", "задумливий pensativo"), ("🙃", "догори ногами al revés"),
    ("😉", "підморгує guiño"), ("😘", "поцілунок beso"), ("🥰", "любов amor"), ("🤮", "нудить asco"),
    ("🤢", "огида náusea"), ("🥵", "жарко calor"), ("🤑", "гроші dinero"), ("🧐", "монокль detective"),
    ("😏", "хитра посмішка sonrisa"), ("😵", "запаморочення mareo"), ("🫣", "підглядає peek"),
    ("👆", "вгору arriba"), ("👇", "вниз abajo"), ("👉", "вправо derecha"), ("🤝", "рукостискання trato"),
    ("🙏", "прошу gracias"), ("👏", "оплески aplauso"), ("💪", "сила fuerza"), ("🤌", "італійський жест"),
    ("🫵", "ти tú"), ("🙌", "ура celebrar"), ("🤷", "не знаю ni idea"), ("☝️", "палець arriba dedo"),
    ("🫶", "серце руками corazón manos"), ("📱", "телефон celular"), ("📞", "дзвінок llamada"), ("💬", "чат chat"),
    ("🗣️", "говорить hablar"), ("📣", "оголошення anuncio"), ("🔊", "звук sonido"), ("🔇", "без звуку mudo"),
    ("🎭", "маски teatro"), ("🎬", "кліпер cine"), ("🚩", "прапорець червоний red flag"), ("🔑", "ключ llave"),
    ("💍", "каблучка anillo"), ("💰", "гроші мішок dinero"), ("💸", "гроші летять billetes"), ("🔥", "вогонь fuego"),
    ("⚠️", "увага atención"), ("❗", "знак оклику exclamación"), ("❓", "питання pregunta"), ("‼️", "два оклики"),
    ("💣", "бомба bomba"), ("🕵️", "детектив espía"), ("❤️", "серце corazón"), ("🖤", "чорне серце negro"),
    ("💯", "сто cien"), ("✅", "галочка listo"), ("❌", "хрестик no"), ("🚫", "заборона prohibido"), ("⛔", "стоп alto"),
    ("🍿", "попкорн palomitas"), ("☕", "кава café"), ("🍺", "пиво cerveza"), ("🍻", "пиво cheers"), ("🥂", "тост brindis"),
    ("🍕", "піца pizza"), ("🎉", "свято fiesta"), ("🚗", "машина carro"), ("🏠", "дім casa"), ("🛏️", "ліжко cama"),
    ("💄", "помада labial"), ("👠", "туфлі tacones"), ("👑", "корона corona"), ("👵", "бабуся señora"),
    ("👴", "дідусь señor"), ("👶", "дитина bebé"), ("👩", "жінка mujer"), ("👨", "чоловік hombre"),
    ("💋", "поцілунок beso labios"), ("🐍", "змія serpiente"), ("🐀", "щур rata"), ("🐷", "свиня cerdo"),
    ("⏰", "будильник reloj"), ("⌛", "пісочний годинник tiempo"), ("🧠", "мозок cerebro"), ("🌶️", "перець picante"),
    ("🤦", "фейспалм facepalm"), ("😇", "ангел ángel"), ("🥹", "зворушений conmovido"), ("🤐", "мовчу cierra boca"),
    ("😴", "спить dormido"), ("🫡", "честь saludo"), ("😠", "сердитий enojado"), ("😖", "мука agonía"),
]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    index, miss = [], []
    for ch, words in SET:
        key = cluster_key(ch)
        got = None
        for name in dict.fromkeys([key, key.replace("-fe0f", ""), key + "-fe0f"]):
            try:
                with urllib.request.urlopen(URL.format(name), timeout=30) as r:
                    got = r.read()
                break
            except Exception:
                continue
        if got is None:
            miss.append(ch)
            continue
        im = Image.open(io.BytesIO(got)).convert("RGBA").resize((SIZE, SIZE), Image.LANCZOS)
        im.save(OUT / f"{key}.png", optimize=True)
        index.append({"c": ch, "k": key, "w": words})
    (OUT / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"{len(index)} emoji, missing: {miss}")


if __name__ == "__main__":
    main()
