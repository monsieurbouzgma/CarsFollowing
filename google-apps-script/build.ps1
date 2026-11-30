$ErrorActionPreference = "Stop"

$scriptDirectory = $PSScriptRoot
if (-not $scriptDirectory) {
  $scriptDirectory = Join-Path (Get-Location) "google-apps-script"
}
$root = Split-Path -Parent $scriptDirectory
$utf8 = [System.Text.Encoding]::UTF8
$html = [System.IO.File]::ReadAllText((Join-Path $root "index.html"), $utf8)
$css = [System.IO.File]::ReadAllText((Join-Path $root "styles.css"), $utf8)
$configuration = [System.IO.File]::ReadAllText((Join-Path $root "supabase-config.js"), $utf8)
$javascript = [System.IO.File]::ReadAllText((Join-Path $root "app.js"), $utf8)

$html = $html.Replace(
  '    <link rel="stylesheet" href="./styles.css" />',
  "    <style>`r`n$css`r`n    </style>"
)
$html = $html.Replace(
  '    <script src="./supabase-config.js"></script>',
  "    <script>`r`n$configuration`r`n    </script>"
)
$html = $html.Replace(
  '    <script src="./app.js"></script>',
  "    <script>`r`n$javascript`r`n    </script>"
)

if ($html.Contains('./styles.css') -or $html.Contains('./supabase-config.js') -or $html.Contains('./app.js')) {
  throw "The hosted HTML bundle still contains local asset references."
}

[System.IO.File]::WriteAllText(
  (Join-Path $scriptDirectory "Index.html"),
  $html,
  [System.Text.UTF8Encoding]::new($false)
)
Write-Output "Built google-apps-script\Index.html"
