---
icon: lucide/database
---

# Vulnerabilities: get the data

An administrator of all tenants chooses the **Source** under
**Settings → Vulnerabilities & lifecycle → Vulnerability data**.

| Source | Choose it when | Kept up to date |
|---|---|---|
| **File import** | Nothing may reach the internet from Danbyte or from your browser | When you import new files |
| **Server** | The Danbyte server may reach the internet | Every day at 05:50 |
| **Browser** | The server has no internet access, but your browser has | When you press **Start sync** |

**File import** is chosen from the start. Until you change it, Danbyte contacts none of these services.

## What is sent out {#what-is-contacted}

Only names of products and numbers of vulnerabilities are sent. The names of your devices, their versions and addresses
never are.

| Service | Gives | Is asked about | Server | Browser |
|---|---|---|---|---|
| NVD, `services.nvd.nist.gov` | CVEs | The products you mapped, such as `cisco:ios_xe` | Yes | Yes |
| OSV, `api.osv.dev` | Vulnerabilities in packages | Package names, and the release for Linux packages, such as `Debian:12` | Yes | Yes |
| FIRST, `api.first.org` | EPSS | CVE numbers | Yes | Yes |
| CISA, `www.cisa.gov` | KEV | Nothing, it is one file | Yes | No |
| Microsoft, `api.msrc.microsoft.com` | Fixed builds of Windows | Months, such as `2026-Nov`. Only when Discovery has read a Windows host | Yes | No |

EPSS, KEV and Microsoft can be turned off. With **Use own mirrors** you name your own servers instead. A mirror must use
`https://`.

Vulnerabilities in Danbyte itself come with the [update check](../../getting-started/upgrading.md#security-problems),
whichever source you choose. Map the application *Danbyte* to see them on the servers it runs on. **Suggest mappings**
has it ready.

## The server gets it {#server-mode}

1. Let the server reach the five addresses above. `HTTPS_PROXY` and `NO_PROXY` in the server's settings are used.
2. Choose the server as **Source** and save.
3. Press **Refresh now** for the first time. After that it runs every day.

The first time can take long, because NVD allows only 5 requests in 30 seconds. With an API key it allows 50.
[Ask NVD for a key](https://nvd.nist.gov/developers/request-an-api-key) and enter it as **NVD API key**. It is stored
encrypted, never shown again and only sent to NVD.

A new mapping gets its data at once. A failed run goes on where it stopped when you start it again within 20 hours.

## Your browser gets it {#browser-mode}

1. Choose the browser as **Source** and save.
2. Press **Sync in this browser**. A page opens and names the servers your browser will contact.
3. Enter an **NVD API key** if you have one. It stays on the page and is never sent to Danbyte.
4. Press **Start sync** and leave the page open.

Do this after you map new products, and about once a week. You must be signed in in the browser, an API token can't do
it.

- If you close the page, open it again and it goes on. After 30 minutes without progress the run is stopped. You can go
  on with it for 20 hours.
- Only one update runs at a time. Another administrator must wait.
- KEV's dates come with the CVEs. Only the mark for ransomware is missing. [Import](#upload-airgapped-installs) the KEV
  file to get it.
- Microsoft's data can't be read by a browser. Import it as files.

!!! note "When the page says a server is blocked"
    The web server of Danbyte must allow the browser to reach these servers, in `connect-src` of its
    `Content-Security-Policy`. Danbyte's own nginx file allows NVD, OSV and FIRST. Add your **mirror** there yourself.
    The mirror must also allow requests from other sites (CORS). The Docker image needs nothing.

## Import files {#upload-airgapped-installs}

1. Download the files on a computer with internet access:

    ```sh
    # NVD: one product, or everything that changed lately
    curl -o ios_xe.json 'https://services.nvd.nist.gov/rest/json/cves/2.0?virtualMatchString=cpe:2.3:o:cisco:ios_xe&resultsPerPage=2000'
    curl -O https://nvd.nist.gov/feeds/json/cve/2.0/nvdcve-2.0-modified.json.gz
    # OSV: one ecosystem
    curl -O https://osv-vulnerabilities.storage.googleapis.com/PyPI/all.zip
    # Microsoft: one file per month
    curl -H 'Accept: application/json' -o 2026-Nov.json https://api.msrc.microsoft.com/cvrf/v3.0/cvrf/2026-Nov
    # KEV and EPSS
    curl -O https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json
    curl -LO https://epss.empiricalsecurity.com/epss_scores-current.csv.gz
    ```

2. On the **Vulnerability data** card, choose **What is in the file** and press **Import file**.
3. Import NVD, OSV and Microsoft first, then KEV and EPSS. These two only add to CVEs that are already there.

| File | Formats |
|---|---|
| NVD records | `.json`, `.json.gz` or a `.zip` of them: an answer of the API 2.0, or a feed |
| OSV advisories | `.zip`, `.json` or `.json.gz` |
| Microsoft updates | `.json` or `.json.gz`. Refused until Discovery has read a Windows host. The last twelve months are enough |
| CISA KEV | `.json` or `.csv` |
| EPSS scores | `.csv` or `.csv.gz` |

Without `Accept: application/json` Microsoft sends XML, which can't be read. To import from a script, use the
[API](../../reference/api/vulnerabilities.md#import).

When nothing was stored, look at the counts of the run:

| Count | Means |
|---|---|
| `not_tracked` | No mapping for these products. [Map them](mappings.md), then import the file again |
| `not_in_store` | KEV or EPSS for a CVE you don't have. Import NVD or OSV first |
| `unchanged` | It was already there |
| `invalid` | The record is broken and was left out |

### Limits {#limits}

| | |
|---|---|
| File size | 512 MB. [`DANBYTE_VULN_IMPORT_MAX_BYTES`](../../reference/settings.md#vulnerability-data-uploads-danbyte_vuln_import_max_bytes) changes it |
| Size when unpacked | 3 GB. KEV 64 MB, EPSS 512 MB, a Microsoft month 256 MB |
| One record | 8 MB |
| Records in a file, files in a zip | 500,000 |

A file over a limit fails with a message. What was read before that is kept.
