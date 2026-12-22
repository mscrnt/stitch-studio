"""What the messages say, in the six languages of the app. Another language gets English.

{LINK} and {USERNAME} are all that is ever put in. A username is only told to a mailbox that is known to be that person's:
somebody who writes to a stranger's address must not be able to choose any of the words.
"""
from app.mail.post import filled

# kind: {language: (subject, text)}
LETTERS = {
    "join": {
        "en": ("Finish signing up for Stitch Studio",
               "Hello,\n\nsomebody asked for an account at Stitch Studio with this email address. If that was you, open this link and choose a username and a password:\n\n{LINK}\n\n"
               "The link works for two hours and only once. If it was not you, you do not have to do anything: without the link no account is made."),
        "no": ("Fullfør registreringen i Stitch Studio",
               "Hei,\n\nnoen har bedt om en konto i Stitch Studio med denne e-postadressen. Hvis det var deg, åpner du denne lenken og velger brukernavn og passord:\n\n{LINK}\n\n"
               "Lenken virker i to timer og bare én gang. Hvis det ikke var deg, trenger du ikke å gjøre noe: Uten lenken blir det ikke laget noen konto."),
        "de": ("Registrierung bei Stitch Studio abschließen",
               "Guten Tag,\n\njemand möchte mit dieser E-Mail-Adresse ein Konto bei Stitch Studio. Wenn Sie das waren, öffnen Sie diesen Link und wählen Sie einen Benutzernamen und ein Passwort:\n\n{LINK}\n\n"
               "Der Link funktioniert zwei Stunden lang und nur einmal. Wenn Sie es nicht waren, müssen Sie nichts tun: Ohne den Link entsteht kein Konto."),
        "fr": ("Terminez votre inscription à Stitch Studio",
               "Bonjour,\n\nquelqu’un a demandé un compte Stitch Studio avec cette adresse e-mail. Si c’était vous, ouvrez ce lien et choisissez un nom d’utilisateur et un mot de passe :\n\n{LINK}\n\n"
               "Le lien fonctionne pendant deux heures et une seule fois. Si ce n’était pas vous, vous n’avez rien à faire : sans le lien, aucun compte n’est créé."),
        "es": ("Termina tu registro en Stitch Studio",
               "Hola:\n\nalguien ha pedido una cuenta en Stitch Studio con esta dirección de correo. Si has sido tú, abre este enlace y elige un nombre de usuario y una contraseña:\n\n{LINK}\n\n"
               "El enlace funciona durante dos horas y una sola vez. Si no has sido tú, no tienes que hacer nada: sin el enlace no se crea ninguna cuenta."),
        "hu": ("Fejezd be a regisztrációt a Stitch Studióban",
               "Szia!\n\nValaki fiókot kért a Stitch Studióban ezzel az e-mail-címmel. Ha te voltál, nyisd meg ezt a linket, és válassz felhasználónevet és jelszót:\n\n{LINK}\n\n"
               "A link két óráig és csak egyszer használható. Ha nem te voltál, nincs teendőd: a link nélkül nem jön létre fiók."),
    },
    "already": {
        "en": ("You already have an account at Stitch Studio",
               "Hello,\n\nsomebody entered this email address at Stitch Studio for a new account or as the address of another one. It already belongs to your account {USERNAME}, so nothing has changed.\n\n"
               "If that was you: sign in as {USERNAME}. If you do not know your password any more, use \"Forgot password\" on the sign-in page. If it was not you, you do not have to do anything."),
        "no": ("Du har allerede en konto i Stitch Studio",
               "Hei,\n\nnoen skrev inn denne e-postadressen i Stitch Studio for en ny konto eller som adresse for en annen konto. Den hører allerede til kontoen din {USERNAME}, så ingenting er endret.\n\n"
               "Hvis det var deg: Logg inn som {USERNAME}. Husker du ikke passordet, bruker du «Glemt passord» på innloggingssiden. Hvis det ikke var deg, trenger du ikke å gjøre noe."),
        "de": ("Sie haben schon ein Konto bei Stitch Studio",
               "Guten Tag,\n\njemand hat diese E-Mail-Adresse bei Stitch Studio für ein neues Konto oder als Adresse eines anderen Kontos eingegeben. Sie gehört schon zu Ihrem Konto {USERNAME}, deshalb hat sich nichts geändert.\n\n"
               "Wenn Sie das waren: Melden Sie sich als {USERNAME} an. Wenn Sie Ihr Passwort nicht mehr wissen, verwenden Sie „Passwort vergessen“ auf der Anmeldeseite. Wenn Sie es nicht waren, müssen Sie nichts tun."),
        "fr": ("Vous avez déjà un compte Stitch Studio",
               "Bonjour,\n\nquelqu’un a saisi cette adresse e-mail dans Stitch Studio pour un nouveau compte ou comme adresse d’un autre compte. Elle appartient déjà à votre compte {USERNAME}, donc rien n’a changé.\n\n"
               "Si c’était vous : connectez-vous avec le nom {USERNAME}. Si vous ne connaissez plus votre mot de passe, utilisez « Mot de passe oublié » sur la page de connexion. Si ce n’était pas vous, vous n’avez rien à faire."),
        "es": ("Ya tienes una cuenta en Stitch Studio",
               "Hola:\n\nalguien ha escrito esta dirección de correo en Stitch Studio para una cuenta nueva o como dirección de otra cuenta. Ya pertenece a tu cuenta {USERNAME}, así que no ha cambiado nada.\n\n"
               "Si has sido tú: inicia sesión como {USERNAME}. Si ya no sabes tu contraseña, usa «He olvidado la contraseña» en la página de inicio de sesión. Si no has sido tú, no tienes que hacer nada."),
        "hu": ("Már van fiókod a Stitch Studióban",
               "Szia!\n\nValaki megadta ezt az e-mail-címet a Stitch Studióban egy új fiókhoz vagy egy másik fiók címeként. A cím már a te fiókodhoz tartozik ({USERNAME}), ezért semmi sem változott.\n\n"
               "Ha te voltál: jelentkezz be {USERNAME} néven. Ha már nem tudod a jelszavadat, használd az „Elfelejtett jelszó” lehetőséget a bejelentkezési oldalon. Ha nem te voltál, nincs teendőd."),
    },
    "address": {
        "en": ("Confirm your email address for Stitch Studio",
               "Hello,\n\na member of Stitch Studio entered this email address as their own. If that was you, open this link while you are signed in and confirm it:\n\n{LINK}\n\n"
               "The link works for two hours and only once. If it was not you, do not open it. Nothing happens then."),
        "no": ("Bekreft e-postadressen din for Stitch Studio",
               "Hei,\n\net medlem av Stitch Studio har oppgitt denne e-postadressen som sin. Hvis det var deg, åpner du denne lenken mens du er logget inn, og bekrefter:\n\n{LINK}\n\n"
               "Lenken virker i to timer og bare én gang. Hvis det ikke var deg, lar du være å åpne den. Da skjer det ingenting."),
        "de": ("Bestätigen Sie Ihre E-Mail-Adresse für Stitch Studio",
               "Guten Tag,\n\nein Mitglied von Stitch Studio hat diese E-Mail-Adresse als die eigene angegeben. Wenn Sie das waren, öffnen Sie diesen Link, während Sie angemeldet sind, und bestätigen Sie sie:\n\n{LINK}\n\n"
               "Der Link funktioniert zwei Stunden lang und nur einmal. Wenn Sie es nicht waren, öffnen Sie ihn nicht. Dann passiert nichts."),
        "fr": ("Confirmez votre adresse e-mail pour Stitch Studio",
               "Bonjour,\n\nun membre de Stitch Studio a indiqué cette adresse e-mail comme étant la sienne. Si c’était vous, ouvrez ce lien en étant connecté et confirmez-la :\n\n{LINK}\n\n"
               "Le lien fonctionne pendant deux heures et une seule fois. Si ce n’était pas vous, ne l’ouvrez pas. Il ne se passera rien."),
        "es": ("Confirma tu dirección de correo para Stitch Studio",
               "Hola:\n\nalguien de Stitch Studio ha indicado esta dirección de correo como suya. Si has sido tú, abre este enlace con la sesión iniciada y confírmala:\n\n{LINK}\n\n"
               "El enlace funciona durante dos horas y una sola vez. Si no has sido tú, no lo abras. Así no pasa nada."),
        "hu": ("Erősítsd meg az e-mail-címedet a Stitch Studióhoz",
               "Szia!\n\nA Stitch Studio egyik tagja ezt az e-mail-címet adta meg sajátjaként. Ha te voltál, nyisd meg ezt a linket bejelentkezve, és erősítsd meg:\n\n{LINK}\n\n"
               "A link két óráig és csak egyszer használható. Ha nem te voltál, ne nyisd meg. Ilyenkor nem történik semmi."),
    },
    "reset": {
        "en": ("Choose a new password for Stitch Studio",
               "Hello {USERNAME},\n\nsomebody asked for a new password for your Stitch Studio account. If that was you, open this link and choose one:\n\n{LINK}\n\n"
               "The link works for 30 minutes and only once. If it was not you, you do not have to do anything: your password stays as it is."),
        "no": ("Velg et nytt passord for Stitch Studio",
               "Hei {USERNAME},\n\nnoen har bedt om et nytt passord for Stitch Studio-kontoen din. Hvis det var deg, åpner du denne lenken og velger et:\n\n{LINK}\n\n"
               "Lenken virker i 30 minutter og bare én gang. Hvis det ikke var deg, trenger du ikke å gjøre noe: Passordet ditt er som før."),
        "de": ("Wählen Sie ein neues Passwort für Stitch Studio",
               "Guten Tag {USERNAME},\n\njemand möchte ein neues Passwort für Ihr Konto bei Stitch Studio. Wenn Sie das waren, öffnen Sie diesen Link und wählen Sie eines:\n\n{LINK}\n\n"
               "Der Link funktioniert 30 Minuten lang und nur einmal. Wenn Sie es nicht waren, müssen Sie nichts tun: Ihr Passwort bleibt, wie es ist."),
        "fr": ("Choisissez un nouveau mot de passe pour Stitch Studio",
               "Bonjour {USERNAME},\n\nquelqu’un a demandé un nouveau mot de passe pour votre compte Stitch Studio. Si c’était vous, ouvrez ce lien et choisissez-en un :\n\n{LINK}\n\n"
               "Le lien fonctionne pendant 30 minutes et une seule fois. Si ce n’était pas vous, vous n’avez rien à faire : votre mot de passe reste le même."),
        "es": ("Elige una contraseña nueva para Stitch Studio",
               "Hola, {USERNAME}:\n\nalguien ha pedido una contraseña nueva para tu cuenta de Stitch Studio. Si has sido tú, abre este enlace y elige una:\n\n{LINK}\n\n"
               "El enlace funciona durante 30 minutos y una sola vez. Si no has sido tú, no tienes que hacer nada: tu contraseña sigue igual."),
        "hu": ("Válassz új jelszót a Stitch Studióhoz",
               "Szia, {USERNAME}!\n\nValaki új jelszót kért a Stitch Studio-fiókodhoz. Ha te voltál, nyisd meg ezt a linket, és válassz egyet:\n\n{LINK}\n\n"
               "A link 30 percig és csak egyszer használható. Ha nem te voltál, nincs teendőd: a jelszavad nem változik."),
    },
    "password_changed": {
        "en": ("Your Stitch Studio password was changed",
               "Hello {USERNAME},\n\na new password was chosen for your account with a link that was sent to this address. Everybody who was signed in to it has to sign in again.\n\nIf that was not you, tell an administrator of your Stitch Studio now."),
        "no": ("Passordet ditt i Stitch Studio er endret",
               "Hei {USERNAME},\n\ndet er valgt et nytt passord for kontoen din med en lenke som ble sendt til denne adressen. Alle som var logget inn på den, må logge inn på nytt.\n\nHvis det ikke var deg, må du si fra til en administrator av Stitch Studio nå."),
        "de": ("Ihr Passwort für Stitch Studio wurde geändert",
               "Guten Tag {USERNAME},\n\nfür Ihr Konto wurde mit einem Link, der an diese Adresse ging, ein neues Passwort gewählt. Alle, die dort angemeldet waren, müssen sich neu anmelden.\n\nWenn Sie das nicht waren, sagen Sie es jetzt einer Administratorin oder einem Administrator Ihres Stitch Studio."),
        "fr": ("Votre mot de passe Stitch Studio a été changé",
               "Bonjour {USERNAME},\n\nun nouveau mot de passe a été choisi pour votre compte avec un lien envoyé à cette adresse. Toutes les personnes qui y étaient connectées doivent se reconnecter.\n\nSi ce n’était pas vous, prévenez maintenant un administrateur de votre Stitch Studio."),
        "es": ("Se ha cambiado tu contraseña de Stitch Studio",
               "Hola, {USERNAME}:\n\nse ha elegido una contraseña nueva para tu cuenta con un enlace enviado a esta dirección. Quien tuviera la sesión iniciada tiene que volver a entrar.\n\nSi no has sido tú, avisa ahora a un administrador de tu Stitch Studio."),
        "hu": ("Megváltozott a Stitch Studio-jelszavad",
               "Szia, {USERNAME}!\n\nEgy erre a címre küldött linkkel új jelszót választottak a fiókodhoz. Aki be volt jelentkezve, annak újra be kell jelentkeznie.\n\nHa nem te voltál, szólj most a Stitch Studio egyik adminisztrátorának."),
    },
    "address_changed": {
        "en": ("Your Stitch Studio account has another email address now",
               "Hello {USERNAME},\n\nyour account does not use this email address any more. A forgotten password can no longer be replaced with a message to it.\n\nIf that was not you, tell an administrator of your Stitch Studio now."),
        "no": ("Stitch Studio-kontoen din har fått en annen e-postadresse",
               "Hei {USERNAME},\n\nkontoen din bruker ikke lenger denne e-postadressen. Et glemt passord kan ikke lenger byttes med en melding hit.\n\nHvis det ikke var deg, må du si fra til en administrator av Stitch Studio nå."),
        "de": ("Ihr Konto bei Stitch Studio hat jetzt eine andere E-Mail-Adresse",
               "Guten Tag {USERNAME},\n\nIhr Konto verwendet diese E-Mail-Adresse nicht mehr. Ein vergessenes Passwort lässt sich nicht mehr mit einer Nachricht an sie ersetzen.\n\nWenn Sie das nicht waren, sagen Sie es jetzt einer Administratorin oder einem Administrator Ihres Stitch Studio."),
        "fr": ("Votre compte Stitch Studio a une autre adresse e-mail",
               "Bonjour {USERNAME},\n\nvotre compte n’utilise plus cette adresse e-mail. Un mot de passe oublié ne peut plus être remplacé par un message envoyé ici.\n\nSi ce n’était pas vous, prévenez maintenant un administrateur de votre Stitch Studio."),
        "es": ("Tu cuenta de Stitch Studio tiene ahora otra dirección de correo",
               "Hola, {USERNAME}:\n\ntu cuenta ya no usa esta dirección de correo. Una contraseña olvidada ya no se puede cambiar con un mensaje enviado aquí.\n\nSi no has sido tú, avisa ahora a un administrador de tu Stitch Studio."),
        "hu": ("A Stitch Studio-fiókodnak más e-mail-címe lett",
               "Szia, {USERNAME}!\n\nA fiókod már nem ezt az e-mail-címet használja. Az elfelejtett jelszót többé nem lehet egy ide küldött üzenettel lecserélni.\n\nHa nem te voltál, szólj most a Stitch Studio egyik adminisztrátorának."),
    },
    "test": {
        "en": ("Stitch Studio: test message", "This is a test message. Stitch Studio can send email with the settings you saved."),
        "no": ("Stitch Studio: testmelding", "Dette er en testmelding. Stitch Studio kan sende e-post med innstillingene du lagret."),
        "de": ("Stitch Studio: Testnachricht", "Dies ist eine Testnachricht. Stitch Studio kann mit den gespeicherten Einstellungen E-Mails senden."),
        "fr": ("Stitch Studio : message de test", "Ceci est un message de test. Stitch Studio peut envoyer des e-mails avec les réglages enregistrés."),
        "es": ("Stitch Studio: mensaje de prueba", "Este es un mensaje de prueba. Stitch Studio puede enviar correo con los ajustes que has guardado."),
        "hu": ("Stitch Studio: próbaüzenet", "Ez egy próbaüzenet. A Stitch Studio a mentett beállításokkal tud e-mailt küldeni."),
    },
}

# Put under a welcome whose own words have no place for {LINK}, so that it is never sent without one.
WELCOME_LINK = {
    "en": "Open this link and sign in. That also confirms that this email address is yours:\n\n{LINK}\n\nThe link works for seven days and only once.",
    "no": "Åpne denne lenken og logg inn. Da er det også bekreftet at denne e-postadressen er din:\n\n{LINK}\n\nLenken virker i sju dager og bare én gang.",
    "de": "Öffnen Sie diesen Link und melden Sie sich an. Damit ist auch bestätigt, dass diese E-Mail-Adresse Ihnen gehört:\n\n{LINK}\n\nDer Link funktioniert sieben Tage lang und nur einmal.",
    "fr": "Ouvrez ce lien et connectez-vous. Cela confirme aussi que cette adresse e-mail est la vôtre :\n\n{LINK}\n\nLe lien fonctionne pendant sept jours et une seule fois.",
    "es": "Abre este enlace e inicia sesión. Así también queda confirmado que esta dirección de correo es tuya:\n\n{LINK}\n\nEl enlace funciona durante siete días y una sola vez.",
    "hu": "Nyisd meg ezt a linket, és jelentkezz be. Ezzel azt is megerősíted, hogy ez az e-mail-cím a tiéd:\n\n{LINK}\n\nA link hét napig és csak egyszer használható.",
}


def opening(origin: str, code: str) -> str:
    """What a message says to open."""
    return f"{origin}/#mail_link={code}"


def write(kind: str, language: str, origin: str = "", link: str = "", username: str = "") -> tuple[str, str]:
    """The subject and the text. `origin` is the configured address of this server and `link` what grants.make() gave."""
    subject, text = LETTERS[kind].get(language) or LETTERS[kind]["en"]
    return subject, filled(text, {"LINK": opening(origin, link), "USERNAME": username}) + "\n\nStitch Studio\n"
