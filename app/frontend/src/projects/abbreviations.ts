/**
 * A small local reference of common crochet abbreviations, in US and UK terms. It explains words; it changes no
 * pattern, decides no pattern's terminology, and is no converter: the same letters can mean different stitches in the
 * two systems (UK "dc" is US "sc"), and only the pattern's own key says which one it uses.
 *
 * Provenance: the correspondences between US and UK names are common craft knowledge, checked against the Craft Yarn
 * Council's published list of standard crochet abbreviations (craftyarncouncil.com, "Crochet Abbreviations"). No text
 * was copied from it or from any other table: every description here was written for Stitch Studio, and is part of it
 * under the project's own licence.
 */

export type Language = 'en' | 'no' | 'de' | 'fr' | 'es' | 'hu';
export interface Term {
  /** The abbreviation in US patterns, and in UK ones when it differs. '' when that system has no common one. */
  us: string; uk: string;
  /** The full name in English, as patterns print it: US first. */
  name: { us: string; uk: string };
  meaning: Record<Language, string>;
}

const same = (abbreviation: string, name: string, meaning: Record<Language, string>): Term => ({ us: abbreviation, uk: abbreviation, name: { us: name, uk: name }, meaning });

export const TERMS: Term[] = [
  same('ch', 'chain', {
    en: 'Pull a loop of yarn through the loop on the hook.', no: 'Trekk en løkke av garnet gjennom løkken på nålen.', de: 'Eine Garnschlinge durch die Schlinge auf der Nadel ziehen.',
    fr: 'Tirer une boucle de fil à travers la boucle sur le crochet.', es: 'Pasar una lazada de hilo por el punto que hay en el ganchillo.', hu: 'Húzz át egy hurkot a horgon lévő hurkon.' }),
  { us: 'sl st', uk: 'ss', name: { us: 'slip stitch', uk: 'slip stitch' }, meaning: {
    en: 'Insert the hook, catch the yarn and pull it through the stitch and the loop on the hook at once. Adds almost no height.',
    no: 'Stikk inn nålen, hent garnet og trekk det gjennom masken og løkken på nålen på én gang. Gir nesten ingen høyde.',
    de: 'Einstechen, Faden holen und durch Masche und Schlinge zugleich ziehen. Fast ohne Höhe.',
    fr: 'Piquer, prendre le fil et le tirer en une fois à travers la maille et la boucle du crochet. Presque sans hauteur.',
    es: 'Insertar el ganchillo, tomar hebra y pasarla a la vez por el punto y por la lazada del ganchillo. Casi no da altura.',
    hu: 'Szúrj be, vedd fel a fonalat, és húzd át egyszerre a szemen és a horgon lévő hurkon. Szinte nem ad magasságot.' } },
  { us: 'sc', uk: 'dc', name: { us: 'single crochet', uk: 'double crochet' }, meaning: {
    en: 'Insert the hook, pull up a loop (2 loops on hook), yarn over and pull through both. The shortest common stitch.',
    no: 'Stikk inn, hent opp en løkke (2 løkker på nålen), kast og trekk gjennom begge. Den laveste vanlige masken.',
    de: 'Einstechen, Schlinge holen (2 Schlingen), umschlagen und durch beide ziehen. Die niedrigste übliche Masche.',
    fr: 'Piquer, ramener une boucle (2 boucles), faire un jeté et passer à travers les deux. La plus basse des mailles courantes.',
    es: 'Insertar, sacar una lazada (2 en el ganchillo), hebra y pasar por ambas. El punto común más bajo.',
    hu: 'Szúrj be, húzz fel egy hurkot (2 hurok), ráhajtás, és húzd át mindkettőn. A legalacsonyabb gyakori szem.' } },
  { us: 'hdc', uk: 'htr', name: { us: 'half double crochet', uk: 'half treble' }, meaning: {
    en: 'Yarn over, insert, pull up a loop (3 loops on hook), yarn over and pull through all three.',
    no: 'Kast, stikk inn, hent opp en løkke (3 løkker), kast og trekk gjennom alle tre.',
    de: 'Umschlag, einstechen, Schlinge holen (3 Schlingen), umschlagen und durch alle drei ziehen.',
    fr: 'Jeté, piquer, ramener une boucle (3 boucles), jeté et passer à travers les trois.',
    es: 'Hebra, insertar, sacar una lazada (3 lazadas), hebra y pasar por las tres.',
    hu: 'Ráhajtás, beszúrás, hurok felhúzása (3 hurok), ráhajtás, és át mind a hármon.' } },
  { us: 'dc', uk: 'tr', name: { us: 'double crochet', uk: 'treble' }, meaning: {
    en: 'Yarn over, insert, pull up a loop (3 loops), then twice: yarn over and pull through two loops.',
    no: 'Kast, stikk inn, hent opp en løkke (3 løkker), så to ganger: kast og trekk gjennom to løkker.',
    de: 'Umschlag, einstechen, Schlinge holen (3 Schlingen), dann zweimal: umschlagen und durch zwei Schlingen ziehen.',
    fr: 'Jeté, piquer, ramener une boucle (3 boucles), puis deux fois : jeté et passer à travers deux boucles.',
    es: 'Hebra, insertar, sacar una lazada (3 lazadas) y dos veces: hebra y pasar por dos lazadas.',
    hu: 'Ráhajtás, beszúrás, hurok (3 hurok), majd kétszer: ráhajtás és át két hurkon.' } },
  { us: 'tr', uk: 'dtr', name: { us: 'treble (triple) crochet', uk: 'double treble' }, meaning: {
    en: 'Yarn over twice, insert, pull up a loop (4 loops), then three times: yarn over and pull through two loops.',
    no: 'Kast to ganger, stikk inn, hent opp en løkke (4 løkker), så tre ganger: kast og trekk gjennom to løkker.',
    de: 'Zwei Umschläge, einstechen, Schlinge holen (4 Schlingen), dann dreimal: umschlagen und durch zwei Schlingen ziehen.',
    fr: 'Deux jetés, piquer, ramener une boucle (4 boucles), puis trois fois : jeté et passer à travers deux boucles.',
    es: 'Dos hebras, insertar, sacar una lazada (4 lazadas) y tres veces: hebra y pasar por dos lazadas.',
    hu: 'Két ráhajtás, beszúrás, hurok (4 hurok), majd háromszor: ráhajtás és át két hurkon.' } },
  { us: 'dtr', uk: 'trtr', name: { us: 'double treble crochet', uk: 'triple treble' }, meaning: {
    en: 'Yarn over three times, insert, pull up a loop (5 loops), then four times: yarn over and pull through two loops.',
    no: 'Kast tre ganger, stikk inn, hent opp en løkke (5 løkker), så fire ganger: kast og trekk gjennom to løkker.',
    de: 'Drei Umschläge, einstechen, Schlinge holen (5 Schlingen), dann viermal: umschlagen und durch zwei Schlingen ziehen.',
    fr: 'Trois jetés, piquer, ramener une boucle (5 boucles), puis quatre fois : jeté et passer à travers deux boucles.',
    es: 'Tres hebras, insertar, sacar una lazada (5 lazadas) y cuatro veces: hebra y pasar por dos lazadas.',
    hu: 'Három ráhajtás, beszúrás, hurok (5 hurok), majd négyszer: ráhajtás és át két hurkon.' } },
  { us: 'yo', uk: 'yrh', name: { us: 'yarn over', uk: 'yarn round hook' }, meaning: {
    en: 'Wrap the yarn over the hook from back to front.', no: 'Legg garnet over nålen bakfra og frem.', de: 'Den Faden von hinten nach vorn um die Nadel legen.',
    fr: 'Passer le fil sur le crochet d’arrière en avant.', es: 'Pasar la hebra por encima del ganchillo de atrás hacia delante.', hu: 'Vezesd a fonalat hátulról előre a horogra.' } },
  same('st(s)', 'stitch(es)', {
    en: 'One stitch, or several. A count in brackets at the end of a row often gives how many there should be.', no: 'Én maske eller flere. Et tall i parentes på slutten av en rad sier ofte hvor mange det skal være.',
    de: 'Eine oder mehrere Maschen. Eine Zahl in Klammern am Reihenende nennt oft die Soll-Anzahl.', fr: 'Une ou plusieurs mailles. Un nombre entre parenthèses en fin de rang indique souvent le total attendu.',
    es: 'Uno o varios puntos. Un número entre paréntesis al final de la vuelta suele dar el total esperado.', hu: 'Egy vagy több szem. A sor végén zárójelben álló szám gyakran a kívánt szemszámot adja.' }),
  { us: 'sk', uk: 'miss', name: { us: 'skip', uk: 'miss' }, meaning: {
    en: 'Leave the named stitch(es) unworked and go on in the next one.', no: 'Hopp over den nevnte masken og fortsett i neste.', de: 'Die genannte(n) Masche(n) übergehen und in der nächsten weiterarbeiten.',
    fr: 'Sauter la ou les mailles indiquées et continuer dans la suivante.', es: 'Saltar el punto o los puntos indicados y seguir en el siguiente.', hu: 'Hagyd ki a megnevezett szem(ek)et, és a következőbe dolgozz.' } },
  same('inc', 'increase', {
    en: 'Work two (or more) stitches into the same stitch, so the row grows.', no: 'Hekle to (eller flere) masker i samme maske, så raden øker.', de: 'Zwei (oder mehr) Maschen in dieselbe Masche arbeiten, die Reihe wird länger.',
    fr: 'Faire deux mailles (ou plus) dans la même maille pour élargir le rang.', es: 'Tejer dos (o más) puntos en el mismo punto para aumentar.', hu: 'Ugyanabba a szembe két (vagy több) szemet horgolj, így nő a sor.' }),
  same('dec', 'decrease', {
    en: 'Join two (or more) stitches into one, so the row shrinks. Often written as "…2tog".', no: 'Slå sammen to (eller flere) masker til én, så raden minker. Skrives ofte «…2tog».',
    de: 'Zwei (oder mehr) Maschen zu einer zusammenfassen, die Reihe wird kürzer. Oft „…2tog“.', fr: 'Réunir deux mailles (ou plus) en une pour diminuer. Souvent écrit « …2tog ».',
    es: 'Unir dos (o más) puntos en uno para disminuir. A menudo «…2tog».', hu: 'Két (vagy több) szemet egybe fogj össze, így fogy a sor. Gyakran „…2tog”.' }),
  { us: 'sc2tog', uk: 'dc2tog', name: { us: 'single crochet two together', uk: 'double crochet two together' }, meaning: {
    en: 'Pull up a loop in each of the next two stitches (3 loops on hook), yarn over and pull through all three.',
    no: 'Hent opp en løkke i hver av de to neste maskene (3 løkker), kast og trekk gjennom alle tre.',
    de: 'In jeder der nächsten zwei Maschen eine Schlinge holen (3 Schlingen), umschlagen und durch alle drei ziehen.',
    fr: 'Ramener une boucle dans chacune des deux mailles suivantes (3 boucles), jeté et passer à travers les trois.',
    es: 'Sacar una lazada en cada uno de los dos puntos siguientes (3 lazadas), hebra y pasar por las tres.',
    hu: 'Húzz fel egy-egy hurkot a következő két szemből (3 hurok), ráhajtás, és át mind a hármon.' } },
  { us: 'dc2tog', uk: 'tr2tog', name: { us: 'double crochet two together', uk: 'treble two together' }, meaning: {
    en: 'Work an unfinished double crochet (US) in each of two stitches, leaving the last loop of each on the hook, then yarn over and pull through all.',
    no: 'Hekle et uferdig stav (US dc) i hver av to masker med siste løkke igjen på nålen, kast og trekk gjennom alle.',
    de: 'In zwei Maschen je ein unfertiges Stäbchen (US dc) arbeiten, letzte Schlingen auf der Nadel lassen, umschlagen und durch alle ziehen.',
    fr: 'Faire une bride (US dc) inachevée dans chacune de deux mailles en gardant la dernière boucle, jeté et passer à travers toutes.',
    es: 'Hacer un punto alto (US dc) sin terminar en cada uno de dos puntos, dejando la última lazada, hebra y pasar por todas.',
    hu: 'Két szembe egy-egy befejezetlen pálcát (US dc) horgolj, az utolsó hurkokat a horgon hagyva, majd ráhajtás és át mindegyiken.' } },
  same('FLO', 'front loop only', {
    en: 'Work into the front loop of the stitch only, the one nearer to you.', no: 'Hekle bare i den fremre løkken av masken, den nærmest deg.', de: 'Nur in das vordere Maschenglied einstechen, das näher bei dir liegt.',
    fr: 'Piquer seulement dans le brin avant de la maille, le plus proche de soi.', es: 'Trabajar solo en la hebra delantera del punto, la más cercana a ti.', hu: 'Csak a szem első, hozzád közelebbi szálába szúrj.' }),
  same('BLO', 'back loop only', {
    en: 'Work into the back loop of the stitch only, the one further from you.', no: 'Hekle bare i den bakre løkken av masken, den lengst fra deg.', de: 'Nur in das hintere Maschenglied einstechen, das weiter von dir weg liegt.',
    fr: 'Piquer seulement dans le brin arrière de la maille, le plus éloigné.', es: 'Trabajar solo en la hebra trasera del punto, la más alejada.', hu: 'Csak a szem hátsó, tőled távolabbi szálába szúrj.' }),
  { us: 'FPdc', uk: 'FPtr', name: { us: 'front post double crochet', uk: 'front post treble' }, meaning: {
    en: 'A double crochet (US) worked around the post of the stitch below from the front, so it stands out.',
    no: 'Et stav (US dc) hekla rundt stolpen på masken under, forfra, så den står ut.',
    de: 'Ein Stäbchen (US dc), von vorn um den Stamm der Masche darunter gearbeitet; es tritt hervor.',
    fr: 'Une bride (US dc) faite autour du pied de la maille du dessous, par l’avant, en relief.',
    es: 'Un punto alto (US dc) alrededor del poste del punto de abajo, por delante, en relieve.',
    hu: 'Elölről az alatta lévő szem szára köré horgolt pálca (US dc), kiemelkedik.' } },
  { us: 'BPdc', uk: 'BPtr', name: { us: 'back post double crochet', uk: 'back post treble' }, meaning: {
    en: 'A double crochet (US) worked around the post of the stitch below from the back, so it sinks in.',
    no: 'Et stav (US dc) hekla rundt stolpen på masken under, bakfra, så den ligger bak.',
    de: 'Ein Stäbchen (US dc), von hinten um den Stamm der Masche darunter gearbeitet; es tritt zurück.',
    fr: 'Une bride (US dc) faite autour du pied de la maille du dessous, par l’arrière, en creux.',
    es: 'Un punto alto (US dc) alrededor del poste del punto de abajo, por detrás, hundido.',
    hu: 'Hátulról az alatta lévő szem szára köré horgolt pálca (US dc), hátrébb kerül.' } },
  same('MR', 'magic ring', {
    en: 'An adjustable loop to start working in the round; pulling the tail closes the centre.', no: 'En justerbar ring for å begynne rundt; dra i enden for å lukke midten.',
    de: 'Ein verstellbarer Ring zum Beginn in Runden; Ziehen am Fadenende schließt die Mitte.', fr: 'Un cercle ajustable pour commencer en rond ; tirer le fil ferme le centre.',
    es: 'Un anillo ajustable para empezar en redondo; al tirar de la hebra se cierra el centro.', hu: 'Állítható gyűrű a körben horgolás kezdéséhez; a szálvég meghúzása zárja a közepét.' }),
  same('rnd', 'round', {
    en: 'One time around when working in a circle or tube.', no: 'Én gang rundt når du hekler i ring eller rør.', de: 'Eine Runde, wenn im Kreis oder in Spirale gearbeitet wird.',
    fr: 'Un tour, quand on travaille en rond ou en tube.', es: 'Una vuelta cuando se teje en círculo o en tubo.', hu: 'Egy kör, amikor körben vagy csőben horgolsz.' }),
  same('rep', 'repeat', {
    en: 'Work the marked part again, as often as the pattern says.', no: 'Gjenta den merkede delen så mange ganger som oppskriften sier.', de: 'Den markierten Teil so oft wiederholen, wie die Anleitung sagt.',
    fr: 'Refaire la partie indiquée autant de fois que le modèle le dit.', es: 'Repetir la parte indicada tantas veces como diga el patrón.', hu: 'Ismételd a jelölt részt annyiszor, ahányszor a minta mondja.' }),
  same('sp', 'space', {
    en: 'A gap made by chains or skipped stitches, worked into rather than into a stitch.', no: 'Et hull laget av luftmasker eller hoppede masker; du hekler inn i det.',
    de: 'Eine Lücke aus Luftmaschen oder übergangenen Maschen, in die man einsticht.', fr: 'Un espace formé par des chaînettes ou des mailles sautées, dans lequel on pique.',
    es: 'Un hueco hecho con cadenas o puntos saltados, en el que se trabaja.', hu: 'Láncszemekből vagy kihagyott szemekből adódó rés, amelybe horgolsz.' }),
  same('tog', 'together', {
    en: 'Join the named stitches into one at the end.', no: 'Slå de nevnte maskene sammen til én til slutt.', de: 'Die genannten Maschen am Ende zu einer zusammenfassen.',
    fr: 'Réunir les mailles indiquées en une seule à la fin.', es: 'Unir al final los puntos indicados en uno.', hu: 'A megnevezett szemeket a végén egybe fogd össze.' }),
  same('tch', 'turning chain', {
    en: 'Chains at the start of a row that bring the yarn up to the height of the next stitches.', no: 'Luftmasker i begynnelsen av en rad som gir høyden til de neste maskene.',
    de: 'Luftmaschen am Reihenanfang, die auf die Höhe der folgenden Maschen bringen.', fr: 'Chaînettes en début de rang pour monter à la hauteur des mailles suivantes.',
    es: 'Cadenas al principio de la vuelta que suben a la altura de los puntos siguientes.', hu: 'Sor eleji láncszemek, amelyek a következő szemek magasságába emelnek.' }),
  same('RS / WS', 'right side / wrong side', {
    en: 'The side meant to be seen, and the other one.', no: 'Retten, siden som skal synes, og vrangen.', de: 'Die Vorderseite, die man sehen soll, und die Rückseite.',
    fr: 'L’endroit, le côté visible, et l’envers.', es: 'El derecho, el lado que se ve, y el revés.', hu: 'A színoldal, amely látszik, és a fonákja.' }),
  same('beg', 'beginning', {
    en: 'The start of the row, round or repeat.', no: 'Begynnelsen av raden, omgangen eller gjentakelsen.', de: 'Der Anfang der Reihe, Runde oder Wiederholung.',
    fr: 'Le début du rang, du tour ou de la répétition.', es: 'El principio de la vuelta, la ronda o la repetición.', hu: 'A sor, a kör vagy az ismétlés eleje.' }),
  { us: 'gauge', uk: 'tension', name: { us: 'gauge', uk: 'tension' }, meaning: {
    en: 'How many stitches and rows fit in a measured square. Check it before you start if the size matters.',
    no: 'Hvor mange masker og rader som går på et mål. Sjekk før du begynner hvis størrelsen betyr noe.',
    de: 'Wie viele Maschen und Reihen auf ein gemessenes Quadrat kommen. Vorher prüfen, wenn die Größe zählt.',
    fr: 'Le nombre de mailles et de rangs dans un carré mesuré. À vérifier avant de commencer si la taille compte.',
    es: 'Cuántos puntos y vueltas caben en un cuadrado medido. Compruébalo antes si importa la talla.',
    hu: 'Hány szem és sor fér egy lemért négyzetbe. Kezdés előtt ellenőrizd, ha számít a méret.' } },
  same('FO', 'fasten off', {
    en: 'Cut the yarn and pull the end through the last loop to secure it.', no: 'Klipp garnet og trekk enden gjennom siste løkke for å feste den.', de: 'Faden abschneiden und durch die letzte Schlinge ziehen, um ihn zu sichern.',
    fr: 'Couper le fil et le tirer à travers la dernière boucle pour l’arrêter.', es: 'Cortar el hilo y pasarlo por la última lazada para rematar.', hu: 'Vágd el a fonalat, és húzd át az utolsó hurkon a rögzítéshez.' }),
];

/** Terms whose letters mean another stitch in the other system. Shown with a warning. */
export const AMBIGUOUS = new Set(['dc', 'tr', 'dtr', 'dc2tog']);

/** Finds terms by either abbreviation or name, in either system. Reads; changes nothing. */
export function lookUp(query: string): Term[] {
  const wanted = query.trim().toLowerCase();
  if (!wanted) return TERMS;
  return TERMS.filter(term => [term.us, term.uk, term.name.us, term.name.uk].some(value => value.toLowerCase().includes(wanted)));
}
