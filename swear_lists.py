"""
swear_lists.py — the words the studio can silence: swearing and delicate topics, for every language of the menu.

How to write a pattern (each one must match the WHOLE word):
- Cyrillic: spell it normally. The word and the pattern are flattened the same way (і ї ы → и, є ё э → е, ґ → г, no ь ъ).
- Latin: without accents it matches with and without them («cabron» finds «cabrón»); with an accent it matches only
  that exact spelling («coño» must not find «cono»).
After any change run `python scripts/swear_stats.py <lang>`: it shows every common word of the language that gets caught.
"""
from __future__ import annotations

from typing import Dict, List

# id → label on the button; the same list is TOPICS in frontend/js/editor.js
TOPICS: Dict[str, str] = {
    "drugs": "Наркотики",
    "violence": "Насильство",
    "suicide": "Самогубство",
    "sex": "Секс",
    "weapons": "Зброя",
    "hate": "Ненависть",
    "war": "Війна",
}
DEFAULT_TOPICS = [t for t in TOPICS if t != "war"]  # the war is talked about all the time and is not punished by itself

SWEAR = "swear"
Lists = Dict[str, List[str]]

# Ukrainian and Russian together: people mix them in one sentence, and Whisper writes both
CYRILLIC: Lists = {
    SWEAR: [
        r"(?:на|по|пу|до|за|о|а|от|ві|вы|ни|не|пере|под|пі|пид|при|роз|раз|с|у|што|що)?ху(?:й|я|е|ю|и|ев|ил)\w*",
        r"\w{0,4}пизд\w*", r"пзде?ц\w*",
        r"(?:за|по|на|от|вы|об|у|ві|від|до|про|про|раз|рас|роз|під|под|при|пере|из|зі|не|ни)?(?:е|йи|йо)б(?:а|о|у|и|л|н|т|ш|е(?!л))\w*",
        r"(?:с|в)(?:е|йи|йо)б(?:ал|ат|ут|ен|ыва|ись|ну|аш)\w*", r"(?:е|йо)б", r"(?:е|йо)пт(?:а|ы|ь)?",
        r"\w*(?:долбо|довбо|мозго|недо|худо|мудо)(?:е|йо)б\w*", r"\w{0,3}(?:е|йо)бок(?:и)?", r"уе?йоб\w*",
        r"(?:на|за|до|при|від|у)(?:е|йи|йо)б(?:к|щик)\w*", r"иб(?:е|ать|ати)",
        r"бля(?:т|х)?", r"\w{0,4}бляд\w*",
        r"су(?:ка|ки|ку|ко|ке|кой|кою|чка|чки|чку|чий|чье|чьи|чара|чары)", r"сучар\w*", r"сукин\w*",
        r"муда(?:к|ки|ка|ков|кам|ком|ку|чь\w*)", r"мудил\w*", r"мудоз\w*",
        r"залуп\w*", r"гандон\w*", r"гондон\w*", r"шлюх\w*", r"шльондр\w*", r"хвойд\w*", r"повія", r"повії", r"повію", r"шалав\w*",
        r"курв(?:а|и|у|ы|ой|ою|о|е)?", r"курвин\w*",
        r"пид[оа]р\w*", r"підор\w*", r"педик(?:а|и|у|ом|ов|ам|ів|ами)?", r"педерас\w*", r"пидрил\w*",
        r"(?:об)?говн\w*", r"гавн\w*", r"гівн\w*", r"гімн(?:о|юк\w*)", r"дерьм\w*", r"лайно|лайна|лайном|лайнян\w*",
        r"(?:на|по|за|об|обо|у|вы|ви)?сра(?:ть|ти|л\w*|в|н\w*|к\w*)", r"сраць", r"серун\w*",
        r"жоп\w*", r"дуп(?:а|у|и|і|ою|о)", r"(?:за|на|по|вы|від|под)?дроч\w*", r"ублюд\w*", r"мраз(?:ь|и|ью|ота|оты|оту|ей|ям)", r"сволоч\w*", r"сволот\w*", r"падл(?:а|и|і|у|о|ой|ою)", r"падлю[кч]\w*", r"йбан\w*",
        r"(?:на|по|за|ни|о|от|до|а)?хер(?:ня\w*|ню|ней|ов\w*|а|у|ом|ачи\w*|ить|ит|ну\w*|ац\w*)?",
        r"(?:от|вы|пере|за|по|від)?трах(?:ать|аю\w*|ает\w*|ал\w*|нул\w*|нуть|ну\w*|ати|ав|нув)", r"чмо", r"чмош\w*", r"мандавош\w*",
    ],
    "drugs": [
        r"нарк(?:от|оман|одил|обарон|обизнес|отраф|оторг|окарт|оша|ша)\w*", r"герої?н(?:а|у|ом|ов\w*)?", r"героин(?:а|у|ом|ов\w*)?", r"кокаин\w*", r"\w{0,4}амфетамин\w*",
        r"фентанил\w*", r"марихуан\w*", r"канн?абис\w*", r"гашиш\w*", r"спайс(?:а|у|ы|и|ом)?", r"мефедрон\w*", r"метадон\w*", r"трамадол\w*",
        r"кетамин\w*", r"конопл(?!янк)\w*", r"екстази", r"экстази", r"лсд", r"мдма", r"анаш(?:а|и|у|ой)", r"опиум\w*", r"опиат\w*", r"опиоид\w*", r"передоз\w*",
    ],
    "violence": [
        r"уб(?:ил\w*|ив|ить|ити|ий|ей|ейте|ью|ьют|ьет|ьем|ьешь|юсь)", r"убит(?:а|о|ы|и|ий|ый|ого|ому|им|ых|их|ыми|ими|ая|ой|ую|ые|ою)?", r"убийств\w*", r"убийц\w*", r"убива\w*", r"убиен\w*",
        r"заріза(?:в|л|т|н)\w*", r"зареза(?:л|т|н)\w*", r"застрел(?:ил|ит|ен|ю|ят|ив|и)\w*", r"застріл(?:ив|ил|ит|ен|ю|и)\w*", r"пристрел(?:ил|ит|ен|ю)\w*",
        r"расстрел\w*", r"розстріл\w*", r"задуш(?:ил|ив|ит|ен|у)\w*", r"душегуб\w*", r"катуван\w*", r"катува(?:в|л|т)\w*", r"тортур\w*", r"пытк(?:а|и|у|ой|ам|ах|ами)",
        r"труп(?:а|и|ы|у|ом|ов|ів|ам|ах|ами|е)?", r"маньяк\w*", r"маніяк\w*", r"резня|резню|резни", r"різанин\w*", r"расчлен\w*", r"розчлен\w*", r"обезглав\w*", r"обезголов\w*",
        r"геноцид\w*", r"киллер\w*", r"кілер\w*", r"душител\w*",
    ],
    "suicide": [
        r"самогуб\w*", r"самоубий\w*", r"суицид\w*", r"суйицид\w*", r"повесил(?:ся|ась|ись)", r"повеситься", r"повісив(?:ся|сь)", r"повісил(?:ася|ась|ися|ись)", r"повіситися|повіситись",
        r"сел[фь]+харм\w*", r"самоповрежд\w*", r"самоушкодж\w*",
    ],
    "sex": [
        r"секс(?!т|из|ис)\w*", r"порн\w*", r"\w{0,3}насилова\w*", r"изнасил\w*", r"насиль?ник\w*", r"\w{0,2}гвалт(?:у|ів|ов)\w*", r"зґвалт\w*",
        r"педофил\w*", r"минет(?!с)\w*", r"мастурб\w*", r"оргазм\w*", r"оргии|оргия|оргії|оргія", r"проститу\w*", r"эротик\w*", r"эротич\w*", r"вагин\w*", r"вагін\w*",
        r"пенис(?:а|у|ом|ы|и)?", r"инцест\w*", r"эрекц\w*", r"сиськ\w*", r"сисек", r"цицьк\w*", r"трахання", r"кунилингус\w*", r"онлифанс\w*",
    ],
    "weapons": [
        r"оружи\w*", r"збро(?:я|ї|ю|єю)", r"пистолет\w*", r"калашников\w*", r"винтовк\w*", r"гвинтівк\w*", r"рушниц\w*", r"ружь(?:е|я|ю|ем|ями)", r"револьвер\w*",
        r"гранат(?:а|у|ою|ой|ами|омет\w*)", r"бомб(?:а|и|ы|у|ою|ой|і|е|ами|ах|ам)?", r"вибухівк\w*", r"взрывчат\w*", r"вибухов(?:а|у|ої|ою|их)", r"патрон(?:ы|и|ов|ів|ами|ах)", r"тротил\w*", r"динамит(?:а|у|ом)?",
    ],
    "hate": [
        r"террор\w*", r"терор\w*", r"теракт\w*", r"нацис(?:т|тк)\w*", r"нациз\w*", r"неонаци\w*", r"фашис\w*", r"фашиз\w*", r"гитлер\w*", r"голокост\w*", r"холокост\w*",
        r"джихад\w*", r"игил", r"свастик\w*", r"расист\w*", r"расизм\w*", r"антисемит\w*", r"ниггер\w*", r"нігер(?:а|и|ы|ів|ов)?", r"негр(?:а|ы|и|ов|ів|ам|у|ом|итос\w*)?",
        r"жид(?:ы|и|ов|ів|а|ам|івк\w*|овк\w*|яр\w*)?", r"хохл(?:ы|и|ов|ів|ам|ами|а|у|ом)", r"хохол", r"кацап\w*", r"чурк(?:а|и|у|ы|ами)", r"хач(?:и|ей|ик\w*)?",
    ],
    "war": [
        r"войн(?:а|ы|у|е|ой|ам|ах|ами)?", r"війн(?:а|и|у|і|ою|ам|ах|ами)?", r"во[єе]нн\w*", r"воєн", r"обстрел\w*", r"обстріл\w*", r"бомбардуван\w*", r"бомбардировк\w*", r"бомбежк\w*",
        r"вторгнен\w*", r"вторжен\w*", r"окупа(?:ц|нт)\w*", r"оккупа(?:ц|нт)\w*",
    ],
}
# «вбить» in Russian is «to type in, to hammer in», so these are not looked for in a Russian video
UKRAINIAN: Lists = {"violence": [r"вбив(?!ан(?!н))\w*", r"вбил\w*", r"вбит(?:и|о|а|ий|ого|ому|их|им|ими|у|ою)", r"вбийте?", r"вб'(?:ю|є|ють|ємо|єш|єте)", r"вбю|вбють|вбе"]}

# Said in many languages as they are
ENGLISH_CORE: Lists = {
    SWEAR: [r"f+u+c+k\w*", r"motherf\w*", r"shit(?:s|ty|ting|head|hole|ter|ted|show)?", r"bullshit\w*", r"bitch\w*", r"asshole\w*", r"nigg(?:er|a)\w*"],
    "sex": [r"blowjobs?", r"onlyfans"],
    "hate": [r"nazis?", r"hitler\w*"],
    "drugs": [r"mdma", r"lsd", r"ecstasy", r"fentanyl\w*", r"cannabis\w*"],
}
ENGLISH: Lists = {
    SWEAR: [
        r"cunt\w*", r"dicks?", r"dickhead\w*", r"cocks?", r"cocksuck\w*", r"(?:dumb|jack|bad|smart|fat|kick|lazy)?ass", r"asses", r"dumbasses", r"arses?", r"arseholes?", r"whore\w*", r"slut(?:s|ty)?",
        r"fag(?:got\w*|s)?", r"bastards?", r"puss(?:y|ies)", r"wank\w*", r"twats?", r"pricks?", r"retard(?:s|ed)?", r"hoes?", r"goddamn\w*", r"bollocks", r"tits",
    ],
    "drugs": [
        r"drug(?:s|ged|gie|gies)?", r"cocaine", r"heroin", r"meth", r"methamphetamines?", r"amphetamines?", r"marijuana", r"weed", r"overdos\w*", r"ketamine", r"opioids?", r"opium", r"junk(?:ie|ies|y)", r"crackheads?", r"xanax",
    ],
    "violence": [
        r"kill(?:s|ed|ing|ings|er|ers)?", r"murder\w*", r"stabb(?:ed|ing|ings)", r"strangl\w*", r"behead\w*", r"massacr\w*", r"assassin\w*", r"tortur(?:e|ed|es|ing|er|ers)", r"slaughter\w*", r"homicid\w*",
        r"manslaughter", r"genocid\w*", r"corpses?", r"decapitat\w*", r"dismember\w*",
    ],
    "suicide": [r"suicid\w*", r"selfharm\w*"],
    "sex": [
        r"rap(?:e|ed|es|ing|ist|ists)", r"porn\w*", r"sex", r"sexy", r"sexual(?:ly|ity)?", r"masturbat\w*", r"orgasm\w*", r"handjobs?", r"penis(?:es)?", r"vagina\w*", r"dildos?", r"nudes?", r"prostitut\w*", r"hookers?",
        r"pedophil\w*", r"molest\w*", r"incest\w*", r"horny", r"boobs?", r"erections?", r"orgy|orgies", r"cum",
    ],
    "weapons": [r"(?:hand|shot|machine)?guns?", r"gun(?:shot|shots|man|men|fire)", r"pistols?", r"rifles?", r"firearms?", r"weapons?", r"bomb(?:s|er|ers|ing|ings|ed)?", r"explosives?", r"grenades?", r"ammo|ammunition"],
    "hate": [r"terroris\w*", r"neonazis?", r"nazism", r"holocaust", r"isis", r"jihad\w*", r"fascis\w*", r"swastikas?", r"racis(?:t|ts|m)", r"antisemit\w*"],
    "war": [r"wars?", r"warfare", r"invasions?", r"airstrikes?"],
}
POLISH: Lists = {
    SWEAR: [
        r"\w{0,4}kurw\w*", r"kurew\w*", r"c?huj\w*", r"(?:s|wy|za|o|roz|przy|na|po|prze|u|pod|od|do|w)?pierd(?:o|a|z|n)\w*", r"(?:s|wy|za|o|roz|przy|na|po|prze|u|pod|od|ode|do|w|naj|pod|prz)?jeb(?:a|i|n|u|c|o|l|s|z|t)\w*",
        r"\w{0,3}pizd\w*", r"cip(?:a|ka|e|y|ke|ki|ko)", r"kutas\w*", r"gown(?:o|a|em|ian\w*)", r"(?:za|o|ob|po|na|wy)?sra(?:c|m|l|la|li|ny|na|ne|nie|j)", r"dup(?:a|y|e|ie|ko|sko|ek|ka|ki|ki|cia|ami)",
        r"dziwk\w*", r"suk(?:a|i|o|e|ą|insyn\w*)", r"ciot(?:a|y|ą|o)", r"cwel\w*", r"rucha(?:c|la|l|m|my|nie|nko)", r"szmaciarz\w*", r"pedal(?:e|ie|ow)", r"bekart\w*",
    ],
    "drugs": [
        r"narkot\w*", r"narkom\w*", r"cpun\w*", r"(?:na|za|wy)?cpa(?:c|m|l|la|li|nie|ny|na|ja\w*)", r"heroin\w*", r"kokain\w*", r"\w{0,4}amfetamin\w*", r"marihuan\w*", r"mefedron\w*", r"haszysz\w*",
        r"przedawkowa\w*", r"opioid\w*", r"dopalacz\w*", r"diler(?:a|zy|em|ow|ka|ami)?", r"ketamin\w*",
    ],
    "violence": [
        r"zabi(?:c|l|t|j)\w*", r"zaboj(?:c|st)\w*", r"morder\w*", r"\w{0,3}mordowa\w*", r"morduj\w*", r"zastrzel\w*", r"\w?udusi(?:c|l\w*)", r"tortur\w*", r"zwloki|zwlokami|zwlokach", r"trup(?:a|y|em|ow|ami)?", r"ludoboj\w*", r"zadzga\w*",
    ],
    "suicide": [r"samoboj\w*", r"samookalecz\w*"],
    "sex": [
        r"seks(?!iz|is)\w*", r"sex\w*", r"porn\w*", r"gwalt(?:u|y|em|ow|om)?", r"\w?gwalc\w*", r"zgwalc\w*", r"pedofil\w*", r"prostytu\w*", r"masturb\w*", r"orgazm\w*", r"penis\w*", r"wagin\w*", r"erotyczn\w*", r"kazirodz\w*", r"cyc(?:ki|ek|kow|kami|e)",
    ],
    "weapons": [r"broń", r"broni|bronia", r"pistolet\w*", r"karabin\w*", r"strzelb\w*", r"granatnik\w*", r"bomb(?:a|y|e|ie|om|ami|owy|owe|owa|owych)?", r"wybuchow\w*", r"amunicj\w*", r"rewolwer\w*", r"dynamit\w*"],
    "hate": [r"terror\w*", r"zamach(?:u|y|em|ow|owiec|owcy|owca)?", r"nazis\w*", r"nazizm\w*", r"neonazi\w*", r"faszy\w*", r"holokaust\w*", r"holocaust\w*", r"dzihad\w*", r"swastyk\w*", r"rasis\w*", r"rasizm\w*", r"antysemi\w*", r"czarnuch\w*"],
    "war": [r"wojn(?:a|y|e|ie|om|ami|ach)", r"wojen|wojenn\w*", r"inwazj\w*", r"bombardowa\w*", r"okupac\w*|okupant\w*"],
}
GERMAN: Lists = {
    SWEAR: [
        r"\w{0,4}scheiss\w*", r"(?:be|ver|ge|ange|zusammenge)schissen\w*", r"schiss", r"(?:ge|ver|ab|abge|durchge)?fick\w*", r"arsch\w*", r"huren?\w*(?<!huret)", r"fotzen?\w*", r"wichs\w*", r"wix+er\w*", r"gewichst", r"schlampen?\w*",
        r"schwuchtel\w*", r"nutten?\w*", r"missgeburt\w*", r"bastard\w*", r"(?:ver|be|ange)?kack\w*", r"verpiss\w*", r"piss(?:er|e|en|t|nelke)", r"neger\w*", r"kanaken?\w*", r"miststuck\w*", r"miststueck\w*", r"spast\w?\w?", r"schwanzlutscher\w*", r"dreckssau|drecksau",
    ],
    "drugs": [
        r"drogen?\w*(?<!rie)(?<!rien)(?<!riemarkt)", r"kokain\w*", r"heroin\w*", r"\w{0,4}amphetamin\w*", r"crystal ?meth", r"meth", r"marihuana", r"haschisch", r"(?:be|ge|ver)?kiff\w*", r"uberdosis", r"junkies?", r"ketamin\w*", r"opioid\w*", r"koks",
    ],
    "violence": [
        r"töten\w*", r"töte", r"tötet\w*", r"tötung\w*", r"getötet\w*", r"totschlag\w*", r"mord(?:e|es|en|et|ete|fall|falle|opfer|waffe|anschlag|versuch)?", r"\w{0,8}morder\w*", r"ermord\w*", r"umbring\w*", r"umgebracht\w*", r"erschoss\w*", r"erschiess\w*",
        r"erstoch\w*", r"erstech\w*", r"erwurg\w*", r"(?:ge|zu ?tode ?ge)?folter\w*", r"massaker\w*", r"leichen?", r"amok\w*", r"volkermord\w*", r"genozid\w*", r"enthaupt\w*",
    ],
    "suicide": [r"selbstmord\w*", r"suizid\w*", r"selbsttot\w*", r"selbstverletz\w*", r"erhängt\w*"],
    "sex": [
        r"sex", r"sexuell\w*", r"sexual\w*", r"sexy", r"vergewalt\w*", r"\w{0,6}porno\w*", r"prostitu\w*", r"masturb\w*", r"selbstbefriedig\w*", r"orgasm\w*", r"penis\w*", r"vagin\w*", r"padophil\w*", r"padoph\w*", r"inzest\w*", r"titten", r"muschis?", r"erotisch\w*", r"erotik\w*",
    ],
    "weapons": [r"\w{0,6}waffen?(?!l)\w*(?<!stillstand)", r"pistolen?", r"gewehr(?:e|en|s)?", r"maschinengewehr\w*", r"bomben?", r"bombenanschl\w*", r"granaten?", r"sprengstoff\w*", r"munition\w*", r"revolver\w*", r"dynamit"],
    "hate": [r"terror\w*", r"neonazi\w*", r"nazi\w*", r"nationalsozialis\w*", r"holocaust\w*", r"faschis\w*", r"hakenkreuz\w*", r"dschihad\w*", r"rassis\w*", r"antisemit\w*"],
    "war": [r"krieg(?:es)?", r"kriegs(?!te?$)\w+", r"(?:welt|burger|atom|angriffs|\w{2,}land)krieg\w*", r"invasion\w*", r"luftangriff\w*"],
}
FRENCH: Lists = {
    SWEAR: [
        r"putain\w*", r"putes?", r"merd(?:e|es|ique|iques|eux|euse|ier|er)", r"(?:em|de)merd\w*", r"con(?:s|ne|nes|nerie|neries)?", r"connard\w*", r"connass\w*", r"salop(?!ette)\w*", r"\w?encul\w*", r"niqu(?!el)\w*", r"bordels?", r"chi(?:er|ant|ants|ante|antes|asse|ottes|e|es)",
        r"foutre", r"bites?", r"couill(?!ard)\w*", r"bâtard\w*", r"batard\w*", r"pédés?", r"pederast\w*", r"petasse\w*", r"pouf+iasse\w*", r"trouduc\w*", r"culs?", r"branl(?:er|eur|eurs|ette|ettes|e|es|ent)", r"gouines?", r"bougnoul\w*", r"youpin\w*", r"ntm", r"fdp",
    ],
    "drugs": [
        r"drogu\w*", r"cocain\w*", r"heroine", r"heroinoman\w*", r"marijuana", r"beuh", r"\w{0,4}amphetamin\w*", r"overdos\w*", r"toxico(?:man\w*)?", r"stupefiants?", r"deal(?:er|ers|eur|eurs)", r"ketamine", r"junkies?", r"haschisch",
    ],
    "violence": [
        r"tu(?:er|e|es|ee|ees|ez|ent|ait|aient|ant|era|erai|erait|eront|eur|eurs|euse|euses|erie|eries)", r"meurtr(?:e|es|ier|iers|iere|ieres)", r"assassin\w*", r"egorg\w*", r"poignard\w*", r"etrangl\w*", r"massacr\w*", r"tortur\w*", r"decapit\w*", r"cadavres?", r"homicid\w*",
        r"genocid\w*", r"fusillades?", r"feminicid\w*",
    ],
    "suicide": [r"suicid\w*", r"automutil\w*", r"scarifi\w*"],
    "sex": [
        r"sexes?", r"sexy", r"sex", r"sexuel\w*", r"sexual\w*", r"viol(?:s|er|e|ee|ees|es|eur|eurs|euse|ait)?", r"porn\w*", r"prostitu\w*", r"masturb\w*", r"orgasm\w*", r"penis", r"vagin\w*", r"pedophil\w*", r"pedocrimin\w*", r"incest\w*", r"fellations?", r"sodomi\w*", r"nichons?", r"erotiques?",
    ],
    "weapons": [r"armes?", r"pistolets?", r"fusils?", r"flingu\w*", r"kalach\w*", r"bombes?", r"explosifs?", r"grenades?", r"munitions?", r"revolvers?", r"mitraill\w*", r"dynamite"],
    "hate": [r"terroris\w*", r"attentats?", r"nazi(?!on)\w*", r"neonazi\w*", r"holocauste", r"shoah", r"fascis\w*", r"d?jihad\w*", r"daech|daesh", r"racis\w*", r"antisemit\w*", r"negres?", r"negresses?"],
    "war": [r"guerres?", r"invasions?", r"bombardements?"],
}
SPANISH: Lists = {
    SWEAR: [
        r"put(?:a|o|as|os|ita|itas|ada|adas|azo|iza|ero|eria|on|ona)", r"(?:hij[oa]e?|hijue|jue|ijue)put\w*", r"mierd\w*", r"pendej\w*", r"vergas?", r"vergazos?", r"ching(?:a|ar|arl\w*|arte|arse|arme|ad\w*|as|o|os|ue|uen|ues|ate|ando|aron|aste|amos)", r"cabron(?:es|a|as|azo|cito)?", r"culer\w*", r"cul(?:o|os|ito|ote|ones)",
        r"jod(?:er\w*|e|en|es|an|a|ete|ido|ida|idos|idas|iste|io|iendo|imos)", r"foll(?:ar\w*|ando|amos|ado|ada|as|aron|é)", r"cojon\w*", r"coños?", r"marico?n(?:es|a|ada)?", r"maricas?", r"pinches?", r"carajos?", r"gilipoll\w*", r"mamad(?:a|as|or|ores)", r"zorras?", r"perras?", r"culiad\w*",
        r"malparid\w*", r"gonorreas?", r"pelotud\w*", r"puñet(?:a|as|er\w*)", r"ojetes?", r"hdp|hpta",
    ],
    "drugs": [
        r"drog(?:as?|ad[ao]s?|adict\w*|adicc\w*|ar|arse|arme|arte|o)", r"narco(?!lep)\w*", r"cocain\w*", r"heroina", r"heroinoman\w*", r"marihuan\w*", r"marijuana", r"mota", r"\w{0,3}anfetamin\w*", r"fentanil\w*", r"sobredosis", r"extasis", r"porros?", r"yonqui\w*", r"ketamina",
    ],
    "violence": [
        r"mat(?:ar|arl[aeo]s?|arme|arte|arse|arnos|aron|ado|ada|ados|adas|ando|aste|are|aria|arian|aban?|an|anzas?|andol[aeo]s?)", r"mató", r"mátal[aeo]s?", r"asesin\w*", r"homicid\w*", r"feminicid\w*", r"apunal\w*", r"estrangul\w*", r"degoll\w*", r"decapit\w*", r"tortur\w*", r"masacr\w*",
        r"cadaver\w*", r"descuartiz\w*", r"genocid\w*", r"sicari\w*", r"balaceras?", r"secuestr\w*",
    ],
    "suicide": [r"suicid\w*", r"ahorc\w*", r"autolesi\w*"],
    "sex": [
        r"sexos?", r"sexy", r"sexual\w*", r"viol(?:ar|arl[ao]s?|aron|acion|aciones|ador|adores|ad[ao]s?|aban?|an)", r"violó", r"porn\w*", r"prostitu\w*", r"masturb\w*", r"orgasm\w*", r"penes?", r"vagin\w*", r"pedofil\w*", r"pederast\w*", r"incest\w*", r"tetas?", r"tetona?s?", r"eyacul\w*", r"orgias?", r"erotic\w*", r"nudes",
    ],
    "weapons": [r"pistol(?:a|as|ero|eros|etazo)", r"armas?", r"armamentos?", r"rifles?", r"fusil(?:es)?", r"escopetas?", r"granadas", r"bombas?", r"explosivos?", r"balas?", r"balazos?", r"metralletas?", r"revólver(?:es)?", r"municion(?:es)?", r"dinamita"],
    "hate": [r"terroris\w*", r"atentados?", r"nazis?(?:mo|ta|tas)?", r"neonazis?", r"holocausto", r"fascis\w*", r"yihad\w*", r"racis\w*", r"antisemit\w*", r"esvasticas?"],
    "war": [r"guerras?", r"invasion(?:es)?", r"bombarde\w*"],
}
ITALIAN: Lists = {
    SWEAR: [
        r"(?:in|s|stra)?cazz(?!ott|uol)\w*", r"s?merd\w*", r"s?puttan\w*", r"stronz\w*", r"(?:vaf|af|v)?fancul\w*", r"tro(?:ia|ie|iona|ione)", r"\w{0,5}coglion\w*", r"minchi\w*", r"bastard\w*", r"zoccol(?:a|e)", r"mignott\w*", r"cul(?:o|i|one|oni|etto)", r"incul\w*",
        r"fott\w*", r"froci\w*", r"r[ie]cchion\w*", r"fig(?:a|he)", r"negr(?:o|i|a|e)", r"porcoddio|porcodio|diocane|porcamadonna", r"s?caga(?:re|ta|te|to|ti|rsi|ndo)?", r"cacat\w*", r"sborr\w*", r"scop(?:are|ata|ate|ato|arsi|armi|arti|arla)", r"terroni?", r"pompin\w*",
    ],
    "drugs": [
        r"drog(?:a|he|at[oaie]|are|arsi|hi|o)", r"cocain\w*", r"eroina", r"eroinoman\w*", r"marijuana", r"hashish|hascisc", r"spacci(?:o|a|are|ator\w*|ava|avano|ando|avo|ato)", r"overdose", r"tossic(?:odipen|oman)\w*", r"\w{0,3}anfetamin\w*", r"narco\w*(?<!lessia)", r"ketamina",
    ],
    "violence": [
        r"uccid\w*", r"uccis\w*", r"ucciso?r\w*", r"ammazz\w*", r"assassin\w*", r"omicid\w*", r"femminicid\w*", r"accoltell\w*", r"strangol\w*", r"sgozz\w*", r"decapit\w*", r"tortur\w*", r"massacr\w*", r"cadaver\w*", r"genocid\w*", r"strag(?:e|i)", r"squart\w*", r"sparatori\w*",
    ],
    "suicide": [r"suicid\w*", r"impicc(?:are|at\w*|ars\w*|o)", r"autolesion\w*"],
    "sex": [
        r"sess(?:o|i|ual\w*|uale)", r"sexy|sex", r"stupr\w*", r"violentat\w*", r"violentar\w*", r"porn\w*", r"prostitu\w*", r"masturb\w*", r"orgasm\w*", r"pene", r"vagin\w*", r"pedofil\w*", r"incest\w*", r"tett(?:a|e|ona|one)", r"orgi(?:a|e)|orge", r"erotic\w*", r"eiacul\w*",
    ],
    "weapons": [r"arm(?:a|i)", r"pistol\w*", r"fucil(?:e|i|ata|ate)", r"mitragli\w*", r"bomb(?:a|e)", r"esplosiv(?:o|i)", r"granat(?:a|e)", r"munizion\w*", r"proiettil\w*", r"dinamite", r"kalashnikov"],
    "hate": [r"terroris\w*", r"attentat\w*", r"nazis(?:t|m)\w*", r"neonazis\w*", r"fascis(?:t|m)\w*", r"olocausto", r"jihad\w*", r"isis", r"razzis\w*", r"antisemit\w*", r"svastic\w*"],
    "war": [r"guerr(?:a|e)", r"invasion(?:e|i)", r"bombardament\w*"],
}
PORTUGUESE: Lists = {
    SWEAR: [
        r"merd\w*", r"caralh\w*", r"porras?", r"put(?:a|as|o|os|aria|arias|eiro|inha|ona)", r"(?:filh[oa]da)put\w*", r"fod(?:a|as|e|er|em|eu|i|ido|ida|idos|idas|endo|ase|ao|ona|astico)", r"bucet\w*", r"cus?", r"cuz(?:ao|oes|inho)", r"arrombad\w*", r"viad(?:o|os|inho|agem)",
        r"cacetes?", r"cag(?:ar|ou|ando|ada|adas|ado|ao|ona|a)", r"bostas?", r"fdp|pqp|vsf", r"punhet\w*", r"piroc\w*", r"x(?:o|ox)?xotas?", r"xotas?", r"xereca\w*", r"vagabundas?", r"cona", r"escrot[oa]s?",
    ],
    "drugs": [
        r"drog(?:as?|ad[ao]s?|ar|ou|ando|ase)", r"cocain\w*", r"heroina", r"maconh\w*", r"overdoses?", r"trafica(?:nte|ntes|r|va|ndo)", r"narcot\w*", r"\w{0,3}anfetamin\w*", r"fentanil\w*", r"crack", r"cetamina", r"cracudo\w*",
    ],
    "violence": [
        r"mat(?:ar|aram|ar(?:a|ao|ei|ia|em|iam|se|me)|ou|ei|ando|ad[ao]s?|ador|adora|adores|am|anca|ava|avam)", r"assassin\w*", r"homicid\w*", r"feminicid\w*", r"esfaque\w*", r"estrangul\w*", r"degol\w*", r"decapit\w*", r"tortur\w*", r"massacr\w*", r"cadaver\w*", r"esquartej\w*", r"genocid\w*", r"tiroteios?",
        r"chacinas?", r"sequestr\w*",
    ],
    "suicide": [r"suicid\w*", r"enforc(?:ar|ou|ad\w*|ando|amento)", r"automutil\w*"],
    "sex": [
        r"sexos?", r"sexy", r"sexual\w*", r"sexuais", r"estupr\w*", r"viol(?:ada|adas|ador|adores|acao)", r"porn\w*", r"prostitu\w*", r"masturb\w*", r"orgasm\w*", r"penis", r"vagin\w*", r"pedofil\w*", r"incest\w*", r"boquet\w*", r"tesao", r"erotic\w*", r"siririca", r"trans(?:ar|ou|ando|ei|aram|amos)", r"orgias?",
    ],
    "weapons": [r"armas?", r"armamentos?", r"pistolas?", r"revolver(?:es)?", r"fuzil|fuzis", r"espingardas?", r"bombas?", r"explosivos?", r"granadas?", r"municao|municoes", r"metralhadoras?", r"dinamite", r"rifles?"],
    "hate": [r"terroris\w*", r"atentados?", r"nazis?(?:mo|ta|tas)?", r"neonazis\w*", r"holocausto", r"fascis\w*", r"jihad\w*", r"racis\w*", r"antiss?emit\w*", r"suasticas?"],
    "war": [r"guerras?", r"invasao|invasoes", r"bombarde\w*"],
}

# language code → what is looked for in a video in this language
BY_LANGUAGE: Dict[str, List[Lists]] = {
    "uk": [CYRILLIC, UKRAINIAN, ENGLISH_CORE, ENGLISH],
    "ru": [CYRILLIC, ENGLISH_CORE, ENGLISH],
    "en": [ENGLISH_CORE, ENGLISH],
    "pl": [POLISH, ENGLISH_CORE],
    "de": [GERMAN, ENGLISH_CORE],
    "fr": [FRENCH, ENGLISH_CORE],
    "es": [SPANISH, ENGLISH_CORE],
    "it": [ITALIAN, ENGLISH_CORE],
    "pt": [PORTUGUESE, ENGLISH_CORE],
}
# a language without a list: only what can't be an ordinary word there
OTHER: List[Lists] = [CYRILLIC, UKRAINIAN, ENGLISH_CORE]

# ordinary words that look like the patterns above once they are flattened; matched as they are written
SAFE = [
    r"найоб(?:ереж|єм|ширн|тяж)\w*",  # the superlatives: найобережніше
    r"[еэ]бол\w*", r"[еэ]бони", r"херес\w*", r"убы\w*", r"повысил\w*", r"героїнь|героинь", r"bomb[ée]",
    r"cágados?", r"héroïnes",
]
