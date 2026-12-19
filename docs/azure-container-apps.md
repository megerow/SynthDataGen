# Running SynthDataGen as a shared app in Azure Container Apps

One hosted copy for a small team (under ten developers). People sign in with their firm identity, the
app knows who each person is on every request, and loads go to an Azure SQL database over a private
connection. Design and decisions: `docs/specs/multi-user-hosting/DESIGN.md`.

> **Status.** The hosted mode in the app is built and tested (`tests/test_ui_hosted.py`). The Azure
> steps below have **not yet been run end to end**. The commands were checked against Microsoft Learn
> where noted, otherwise written from memory: run `az <command> --help` if one is rejected. The
> walkthrough at the end must pass in a development resource group before anyone relies on this.

## How it works

- **Sign-in is done by the platform**, not the app: Container Apps authentication in front of the app,
  with Microsoft Entra ID (your Okta sign-in federates through it). Anyone not signed in never reaches the app.
- **The platform tells the app who is asking** in the `X-MS-CLIENT-PRINCIPAL-NAME` request header.
  Microsoft states that external requests cannot set these headers, so they are present only when the
  platform set them. In hosted mode the app refuses (401) any request without the header.
- **The user name** is the part before the `@`, lower-case (`Mark.Gerow@example.com` becomes
  `mark.gerow`). It names the person's drafts and runs and is what the `approvers` setting matches. It is
  not the Windows name, so work done in a local copy does not appear in the hosted one.
- **Everyone sees every project**; drafts and run outputs belong to the person who made them. A run is
  visible, cancellable and downloadable only by its owner.
- **One replica.** Running jobs live in the app's memory. A restart or a new revision ends them; they then show as failed.
- Hosted mode is off unless asked for. The local app and Docker Desktop behave exactly as before.

### Settings (command line, or the environment variable)

| Setting | Variable | Meaning |
|---|---|---|
| `--hosted` | `SYNTHGEN_HOSTED=1` | Turn hosted mode on. |
| `--public-host NAME` | `SYNTHGEN_PUBLIC_HOST` | The host name people use, for example `synthgen.<environment>.westus2.azurecontainerapps.io`. Required with `--hosted`. |
| `--user-header NAME` | `SYNTHGEN_USER_HEADER` | Header carrying the user. Default `x-ms-client-principal-name`. |
| `--user-rule local-part\|full` | `SYNTHGEN_USER_RULE` | `local-part` (default) or the whole address. |

Federated and guest accounts may arrive in a different form from a plain address (for example an
`#EXT#` guest). **Before writing the approver list, look at what the header carries for a real developer** (see Verify).

## 1. The hosted safety settings and image

The safety folder is baked into the image. Make a hosted copy **outside this repository** (it holds the
leak-check denylist) from `src/synthgen/safety_defaults/`, and change at least:

```yaml
# <your controlled folder>\safety\safety.yaml  (alongside denylist.txt)
sql_server_allowlist: ["<server>.database.windows.net"]
sql_authentication: true            # the shared SQL login, from secrets
windows_authentication: false       # there is no Windows sign-in in the container
trust_server_certificate_hosts: []
approvers: ["mark.gerow"]           # hosted user names (see above), exact
assistant_max_calls_per_day: 200    # per user; all users share one API key
```

Build, scan and package with it, then push the image to the registry:

```powershell
.\.venv\Scripts\Activate.ps1
.\scripts\release.ps1 -Version 1.1.0 -SafetyDir D:\controlled\safety -CertsDir C:\Users\<you>\SynthDataGen-certs
```

## 2. Network and database (internal only, private)

```powershell
az login
az account set --subscription "<subscription>"
$rg  = "MG-RESOURCE-GROUP"
$loc = az group show -n $rg --query location -o tsv
az provider register --namespace Microsoft.App
az provider register --namespace Microsoft.OperationalInsights
az provider register --namespace Microsoft.Sql
az provider register --namespace Microsoft.ContainerRegistry
az extension add --name containerapp --upgrade

az network vnet create -g $rg -n synthgen-vnet --address-prefixes 10.50.0.0/16
az network vnet subnet create -g $rg --vnet-name synthgen-vnet -n aca-subnet `
  --address-prefixes 10.50.0.0/23 --delegations Microsoft.App/environments
az network vnet subnet create -g $rg --vnet-name synthgen-vnet -n pe-subnet --address-prefixes 10.50.2.0/27

$sql = "synthgen-sql-<unique>"
$pw  = Read-Host "SQL admin password" -MaskInput
az sql server create -g $rg -n $sql -l $loc --admin-user synthgenadmin --admin-password $pw --enable-public-network false
az sql db create -g $rg -s $sql -n synthgen --service-objective S0

$sqlId = az sql server show -g $rg -n $sql --query id -o tsv
az network private-endpoint create -g $rg -n sql-pe --vnet-name synthgen-vnet --subnet pe-subnet `
  --private-connection-resource-id $sqlId --group-id sqlServer --connection-name sql-conn
az network private-dns zone create -g $rg -n privatelink.database.windows.net
az network private-dns link vnet create -g $rg -z privatelink.database.windows.net -n sql-dns-link `
  --virtual-network synthgen-vnet --registration-enabled false
az network private-endpoint dns-zone-group create -g $rg --endpoint-name sql-pe -n default `
  --private-dns-zone privatelink.database.windows.net --zone-name sql
```

Create a least-privilege SQL login for the app (not the admin login) and use that in the secrets below.

## 3. Registry, identity, image

```powershell
$acr = "synthgenacr<unique>"
az acr create -g $rg -n $acr --sku Basic
az identity create -g $rg -n synthgen-id
$idId  = az identity show -g $rg -n synthgen-id --query id -o tsv
$idPid = az identity show -g $rg -n synthgen-id --query principalId -o tsv
az role assignment create --assignee-object-id $idPid --assignee-principal-type ServicePrincipal `
  --role AcrPull --scope (az acr show -n $acr --query id -o tsv)

az acr login -n $acr
docker load -i dist\synthgen-1.1.0.tar
docker tag synthgen:1.1.0 "$acr.azurecr.io/synthgen:1.1.0"
docker push "$acr.azurecr.io/synthgen:1.1.0"
```

## 4. Environment, workspace storage, app

```powershell
$subnetId = az network vnet subnet show -g $rg --vnet-name synthgen-vnet -n aca-subnet --query id -o tsv
az containerapp env create -g $rg -n synthgen-env -l $loc --infrastructure-subnet-resource-id $subnetId --internal-only true
```

`--internal-only true` means the app is reachable only from inside the VNet (Microsoft Learn:
`az containerapp env`). It cannot be changed after the environment is created. Developers need a VPN
or jump host into this VNet; today only admin accounts have that.

**Workspace on Azure Files** (Learn: *Use storage mounts in Azure Container Apps*). Create a storage
account and file share, register it with `az containerapp env storage set --access-mode ReadWrite`,
then declare the volume and mount in the app's YAML (`storageType: AzureFile`, `storageName`, mount
path `/workspace`). The app runs as user id 10001, so the mount needs `uid=10001,gid=10001` and
read/write modes in its mount options (confirm the exact property name in the Learn page).

Create the app (secrets as platform secrets, never in the image):

```powershell
$subst = az containerapp env show -g $rg -n synthgen-env --query properties.defaultDomain -o tsv
$host_ = "synthgen.$subst"
az containerapp create -g $rg -n synthgen --environment synthgen-env `
  --image "$acr.azurecr.io/synthgen:1.1.0" `
  --user-assigned $idId --registry-server "$acr.azurecr.io" --registry-identity $idId `
  --target-port 8765 --ingress external --min-replicas 1 --max-replicas 1 `
  --secrets anthropic-key=<key> sql-uid=<login> sql-pwd=<password> `
  --env-vars SYNTHGEN_HOSTED=1 SYNTHGEN_PUBLIC_HOST=$host_ `
             ANTHROPIC_API_KEY=secretref:anthropic-key `
             SYNTHGEN_SQL_UID=secretref:sql-uid SYNTHGEN_SQL_PWD=secretref:sql-pwd
```

In an internal environment, `--ingress external` means visible inside the VNet, not on the internet.
The image's default command starts the web app. The Docker `HEALTHCHECK` in the image is not used by
Container Apps; it uses its own probes (the default checks the port). Mount the volume through the YAML step above.

## 5. Sign-in (Entra, federated to Okta)

Follow Microsoft Learn, *Authentication and authorization in Azure Container Apps*: register an app in
Entra with the app's redirect URI (`https://<public host>/.auth/login/aad/callback`) and ID tokens enabled, then:

```powershell
az containerapp auth microsoft update -g $rg -n synthgen --client-id <app id> --client-secret <secret> --tenant-id <tenant id> --yes
az containerapp auth update -g $rg -n synthgen --unauthenticated-client-action RedirectToLoginPage --yes
```

Limit sign-in to developers by turning on *Assignment required* for the app's enterprise application in
Entra and assigning the developers' security group to it (this is standard Entra behaviour, not
checked here). Unauthenticated requests are redirected to sign-in; the app also refuses any request
that arrives without the identity header.

## Verify (the walkthrough)

Do this in a development resource group with two developer accounts before relying on it:

1. From a machine on the VPN, open `https://<public host>/`. You are sent to sign-in and come back to the app.
2. **Capture the identity header** a real account produces. Temporarily set `--user-header` to the header
   under test and read the name shown on the app's session screen (`/api/session`, field `user`). Check a plain
   address, a federated one and a guest. If the form is not a plain address, set `--user-rule` or adjust the
   rule (`normalise_identity` in `src/synthgen/ui/security.py`) and re-run the isolation tests.
3. Confirm the platform drops a client-sent copy of the header: with `curl`, send your own
   `X-MS-CLIENT-PRINCIPAL-NAME` and see that the name shown is still yours.
4. The first account creates a project and a draft; the second sees the project but not the draft, and
   cannot open the first's run (404).
5. A named approver can adopt a draft; the other cannot.
6. A generate run and a load into the private Azure SQL database both succeed; a run written to the Azure Files share survives a restart.
7. Ask a question in the assistant; the Log Analytics workspace shows counts, not message text.
8. Restart the revision mid-run: the run then shows as failed.

## Not covered

More than one replica, queued runs, per-user SQL identity, a role model beyond `approvers`, and exposure
to the internet. Add those only after a new plan.
