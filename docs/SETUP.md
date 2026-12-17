# Einrichtung (Phase 0)

Reihenfolge: 1. Server, 2. Microsoft-App-Registrierung, 3. Postfach-Beschränkung, 4. SharePoint-Zugriff, 5. Start und Rückimport, 6. Backup.

Ziel: Das Tool darf **nur** das SAF-Postfach lesen und **nur** in die SharePoint-Site „ISCC Certification“ schreiben. Es braucht kein Passwort eines Menschen.

## 1. Server (Hostinger-VPS)

Voraussetzung: VPS mit Root-Zugang (Ubuntu 24.04 empfohlen). Shared/Web-Hosting reicht nicht.

```bash
# als root
adduser posoc && usermod -aG sudo posoc
# SSH nur mit Schlüssel: in /etc/ssh/sshd_config
#   PasswordAuthentication no
#   PermitRootLogin no
systemctl restart ssh

apt update && apt install -y unattended-upgrades ufw docker.io docker-compose-v2 git gnupg rclone
dpkg-reconfigure -plow unattended-upgrades
ufw default deny incoming && ufw allow OpenSSH && ufw allow 80,443/tcp && ufw enable
usermod -aG docker posoc
```

Datenträger-Verschlüsselung: im Hostinger-Panel prüfen, ob die VPS-Disk verschlüsselt ist. Die Backups werden zusätzlich verschlüsselt (Schritt 6).

## 2. App-Registrierung in Microsoft Entra ID (M365-Admin, ca. 30 Min.)

1. Entra Admin Center → App-Registrierungen → Neu: Name `PoS-PoC-Ablage`, nur dieser Mandant.
2. Zertifikat erzeugen (auf dem Server) und den öffentlichen Teil hochladen:
   ```bash
   mkdir -p secrets && cd secrets
   openssl req -x509 -newkey rsa:3072 -nodes -days 730 -subj "/CN=PoS-PoC-Ablage" \
     -keyout key.pem -out cert.pem
   cat key.pem cert.pem > graph_cert.pem && chmod 600 graph_cert.pem key.pem
   openssl x509 -in cert.pem -noout -fingerprint -sha1 | sed 's/.*=//;s/://g'   # = CLIENT_CERT_THUMBPRINT
   ```
   `cert.pem` unter „Zertifikate und Geheimnisse“ hochladen. Kein Client-Secret anlegen.
3. API-Berechtigungen (Anwendung): **nur** `Sites.Selected` (Microsoft Graph) → Administratorzustimmung erteilen.
   **`Mail.Read` hier NICHT vergeben.** Eine Entra-Zustimmung für Mail.Read gilt für alle Postfächer und hebt die Beschränkung aus Schritt 3 auf.
4. Notieren: Mandanten-ID, Anwendungs-ID (Client-ID) und unter „Unternehmensanwendungen“ die **Objekt-ID** des Dienstprinzipals.

## 3. Postfach-Zugriff auf das SAF-Postfach beschränken (Exchange Online, RBAC for Applications)

Quelle: [Role Based Access Control for Applications in Exchange Online](https://learn.microsoft.com/graph/auth-limit-mailbox-access)

```powershell
Connect-ExchangeOnline
$appId = "<Anwendungs-ID>"; $spObjectId = "<Objekt-ID aus Unternehmensanwendungen>"
$saf = "<Adresse des SAF-Postfachs>"
New-ServicePrincipal -AppId $appId -ObjectId $spObjectId -DisplayName "PoS-PoC-Ablage"
$alias = (Get-Mailbox $saf).Alias
New-ManagementScope -Name "Nur SAFDocs" -RecipientRestrictionFilter "Alias -eq '$alias'"
New-ManagementRoleAssignment -App $spObjectId -Role "Application Mail.Read" -CustomResourceScope "Nur SAFDocs"

# Prüfen: SAF-Postfach muss InScope=True liefern, jedes andere Postfach InScope=False
Test-ServicePrincipalAuthorization -Identity $spObjectId -Resource $saf
Test-ServicePrincipalAuthorization -Identity $spObjectId -Resource "<ein anderes Postfach>"
```

Änderungen können 30 Minuten bis 2 Stunden brauchen, bis sie greifen.

## 4. SharePoint-Zugriff nur für die Site „ISCC Certification“

Ein Admin (Graph Explorer, angemeldet als SharePoint-/Global-Admin, Berechtigung `Sites.FullControl.All` delegiert):

```http
GET https://graph.microsoft.com/v1.0/sites/<tenant>.sharepoint.com:/sites/ISCCCertification
→ "id" notieren = SHAREPOINT_SITE_ID

POST https://graph.microsoft.com/v1.0/sites/{SHAREPOINT_SITE_ID}/permissions
{ "roles": ["write"],
  "grantedToIdentities": [{ "application": { "id": "<Anwendungs-ID>", "displayName": "PoS-PoC-Ablage" } }] }
```

Das Tool legt alles unter `SAF Nachweise PoS-PoC/` ab (Rohablage in `00_Eingang_Original/`). Es überschreibt nie eine bestehende Datei.

Aufbewahrung: Für die Bibliothek ein Aufbewahrungslabel „5 Jahre, nicht löschbar“ in Microsoft Purview setzen, falls die Lizenz es erlaubt (offene Frage im Plan).

## 5. Start und Rückimport

```bash
git clone <repo> pos-poc-tool && cd pos-poc-tool
cp .env.example .env   # Werte eintragen, POSTGRES_PASSWORD lang und zufällig
# secrets/graph_cert.pem aus Schritt 2 hierher
cd deploy && docker compose --env-file ../.env up -d --build
docker compose logs -f worker     # erster Lauf holt alle Mails ab BACKFILL_SINCE
```

Kontrolle über SSH-Tunnel (die API ist in Phase 1 nicht öffentlich):

```bash
ssh -L 8000:127.0.0.1:8000 posoc@<server>
curl localhost:8000/health
```

2026-Register importieren (wenn das Excel aus der manuellen Ablage fertig ist):

```bash
docker compose run --rm -v /pfad/SAF_Nachweisregister.xlsx:/tmp/r.xlsx api python -m app.import_2026 /tmp/r.xlsx
```

## 6. Backup

`deploy/backup.sh` täglich per Cron auf dem Host. Es sichert Datenbank und Originale verschlüsselt (GPG, symmetrisch) und kopiert sie mit `rclone` an einen zweiten Ort (z.B. eine eigene SharePoint-Bibliothek oder S3-Speicher).

```cron
30 2 * * * /home/posoc/pos-poc-tool/deploy/backup.sh >> /home/posoc/backup.log 2>&1
```

Alte Backups werden bewusst nicht automatisch gelöscht. Einmal pro Quartal eine Wiederherstellung auf einem Testsystem prüfen und im ISCC-Log festhalten.

## 7. Oberfläche öffentlich mit Login (Phase 3)

1. **DNS:** A-Eintrag `iscc.360jetfuel.com` → IP des Servers (bei dem, der die Domain 360jetfuel.com verwaltet).
2. **Entra:** App-Registrierungen → PoS-PoC-Ablage → Authentifizierung → Plattform „Web“ hinzufügen → Umleitungs-URI `https://iscc.360jetfuel.com/auth/callback`. Keine Tokens für implizite Flows ankreuzen.
3. **.env auf dem Server:** `PUBLIC_HOST`, `PUBLIC_URL`, `ADMIN_EMAILS` (die eigene Adresse) und `TRAEFIK_NETWORK` setzen. Den Netznamen zeigt `docker network ls` (das Netz, in dem der Traefik-Container hängt).
4. Starten:
   ```bash
   cd ~/pos-poc-tool && git pull && cd deploy
   docker compose -f docker-compose.yml -f docker-compose.public.yml --env-file ../.env up -d --build api
   ```
5. Unter `https://iscc.360jetfuel.com` mit dem Microsoft-Konto anmelden. Wer in `ADMIN_EMAILS` steht, ist beim ersten Login Admin und vergibt unter „Nutzer & Rollen“ allen anderen Zugang.

Rollen: **Admin** (Nutzer verwalten), **Compliance** (prüfen, weitergeben), **Lesen** (ansehen, herunterladen), **Auditor** (befristet lesen inkl. Protokoll). Jeder Download und jede Rollenänderung steht im Protokoll. Ein gesperrtes Microsoft-Konto kann sich nicht mehr anmelden; im Tool zusätzlich auf „gesperrt“ setzen.
