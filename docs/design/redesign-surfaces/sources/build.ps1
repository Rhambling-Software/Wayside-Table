# Rebuilds ../CATALOGUE.md from the ledgers and the files in this folder.
#
#   pwsh docs/design/redesign-surfaces/sources/build.ps1     (Windows PowerShell 5.1 works too)
#
# Inputs, all in this folder unless noted:
#   ../ledgers/ledger-*.md  one table row per feature: "| REF-nnn | ... |"
#   surfaces.json           every surface, in catalogue order: { id, group, name, today, notes }
#   groups.json             the surface groups, in order: { id, name, intro }
#   overrides.json          placement decisions that replace a ledger's own: { REF: { primary, secondary, note } }
#   headers.md              "### ID" blocks: the summary shown at the top of each surface
#   intro.md, appendix.md   the text before the surface index and after the last surface
#
# The build fails if any row does not land on a known surface, so a feature cannot be dropped
# silently. This file is ASCII only on purpose: Windows PowerShell 5.1 misreads a UTF-8 script
# without a byte-order mark.
param([string]$Here = $PSScriptRoot)

$ErrorActionPreference = 'Stop'
$root = Split-Path $Here -Parent
$dot = [char]0x00B7      # middle dot
$dash = [char]0x2014     # em dash
$idPattern = '\b(PUB|SH|HOME|CAMP|SESS|TABLE|PREP|WIKI|ADMIN|EXT|DEV)-\d+\b'

# Windows PowerShell 5.1's ConvertFrom-Json emits a JSON array as one object; unroll it so
# @(Read-Json ...) is the array's items, not a one-element array holding the array.
function Read-Json([string]$name) { (Get-Content (Join-Path $Here $name) -Raw -Encoding utf8 | ConvertFrom-Json) | ForEach-Object { $_ } }
function Split-Row([string]$line) {
  $cells = $line -split '(?<!\\)\|'
  $cells[1..($cells.Count - 2)] | ForEach-Object { $_.Trim() }
}
function Cell([string]$s) { if ($null -eq $s) { return '' }; ($s -replace '\r?\n', ' ' -replace '(?<!\\)\|', '\|').Trim() }

# ---- 1. Parse the ledgers ---------------------------------------------------------------
# Two column orders exist:
#   standard: Ref | Feature | Who | Today | States & variants | Surface
#   API:      Ref | Endpoint | Capability | Who | Surface | Today
$rows = New-Object System.Collections.Generic.List[object]
# Case-sensitive on purpose: Windows globbing would also match LEDGER-SPEC.md.
foreach ($file in Get-ChildItem (Join-Path $root 'ledgers') -File | Where-Object Name -cmatch '^ledger-[A-Z]+\.md$' | Sort-Object Name) {
  $prefix = $file.BaseName -replace '^ledger-', ''
  foreach ($line in Get-Content $file.FullName -Encoding utf8) {
    if ($line -notmatch '^\|\s*[A-Z]+-\d{3}\s*\|') { continue }
    $c = @(Split-Row $line)
    if ($prefix -eq 'API') {
      $feature = "$($c[2]) ($($c[1]))"; $who = $c[3]; $surface = $c[4]
      $today = ($c[5..($c.Count - 1)] -join ' | '); $states = ''
    } else {
      $feature = $c[1]; $who = $c[2]; $today = $c[3]; $surface = $c[$c.Count - 1]
      # A stray pipe inside a cell splits it; fold the extra cells back into States.
      $states = if ($c.Count -gt 5) { ($c[4..($c.Count - 2)] -join ' | ') } else { '' }
    }
    # Planned v4.6.0 work (#121-#126) is not speculative, whatever the sweep wrote.
    if ($prefix -eq 'IS' -and $today -match '#12[1-6]\b' -and $today -notmatch '#(16|17|127|237|238|439)\b') {
      $feature = ($feature -replace '\s*\(speculative\)', '').Trim()
    }
    $ids = @([regex]::Matches($surface, $idPattern) | ForEach-Object { $_.Value })
    $rows.Add([pscustomobject]@{
      ledger = $prefix; ref = $c[0]; feature = $feature; who = $who; today = $today; states = $states
      surfaceRaw = $surface; decision = $null
      primary = $(if ($ids.Count) { $ids[0] } else { $null })
      secondary = @($ids | Select-Object -Skip 1 | Select-Object -Unique)
    })
  }
}

# ---- 2. Apply placement decisions and check every row lands somewhere --------------------
$surfaces = @(Read-Json 'surfaces.json')
$groups = @(Read-Json 'groups.json')
$overrides = Read-Json 'overrides.json'
foreach ($r in $rows) {
  $o = $overrides.PSObject.Properties[$r.ref]
  if (-not $o) { continue }
  $r.primary = $o.Value.primary
  if ($o.Value.PSObject.Properties['secondary']) { $r.secondary = @($o.Value.secondary) }
  if ($o.Value.PSObject.Properties['note']) { $r.decision = $o.Value.note }
}
$known = @{}; foreach ($s in $surfaces) { $known[$s.id] = $s }
$unplaced = @($rows | Where-Object { -not $_.primary -or -not $known.ContainsKey($_.primary) })
if ($unplaced.Count) {
  $unplaced | ForEach-Object { Write-Warning "unplaced: $($_.ref) [$($_.primary)] $($_.surfaceRaw)" }
  throw "$($unplaced.Count) rows have no known primary surface; place them in overrides.json"
}
$badSecondary = @($rows | ForEach-Object { $_.secondary } | Where-Object { $_ -and -not $known.ContainsKey($_) } | Select-Object -Unique)
if ($badSecondary.Count) { throw "unknown secondary surface ids: $($badSecondary -join ', ')" }

# ---- 3. Surface summaries -----------------------------------------------------------------
$headers = @{}
$cur = $null; $buf = New-Object System.Collections.Generic.List[string]
foreach ($line in @(Get-Content (Join-Path $Here 'headers.md') -Encoding utf8) + '### END-0') {
  if ($line -match '^###\s+([A-Z]+-\d+)\b') {
    if ($cur) { $headers[$cur] = ($buf -join "`n").Trim() }
    $cur = $Matches[1]; $buf.Clear()
  } elseif ($cur) { $buf.Add($line) }
}
$missingHeaders = @($surfaces | Where-Object { -not $headers.ContainsKey($_.id) })
if ($missingHeaders.Count) { throw "surfaces with no summary in headers.md: $($missingHeaders.id -join ', ')" }

# ---- 4. Write the catalogue ---------------------------------------------------------------
function Kind($r) { switch ($r.ledger) { 'IS' { 'future' } 'API' { 'backend' } default { 'current' } } }
$sb = New-Object System.Text.StringBuilder
function W([string]$s = '') { [void]$sb.AppendLine($s) }

W '<!-- Generated by sources/build.ps1. Edit the ledgers or the files in sources/, then rebuild. -->'
W
W (Get-Content (Join-Path $Here 'intro.md') -Raw -Encoding utf8).TrimEnd()
W
W '## Surface index'
W
W '| ID | Surface | Built today | Server only | Planned | Also placed here |'
W '|---|---|---:|---:|---:|---:|'
foreach ($s in $surfaces) {
  $p = @($rows | Where-Object primary -eq $s.id)
  W ("| [{0}](#{1}) | {2} | {3} | {4} | {5} | {6} |" -f $s.id, $s.id.ToLower(), (Cell $s.name),
    @($p | Where-Object { (Kind $_) -eq 'current' }).Count, @($p | Where-Object { (Kind $_) -eq 'backend' }).Count,
    @($p | Where-Object { (Kind $_) -eq 'future' }).Count, @($rows | Where-Object { $_.secondary -contains $s.id }).Count)
}
W

foreach ($g in $groups) {
  W "## $($g.id) $dash $($g.name)"
  W
  if ($g.intro) { W $g.intro; W }
  foreach ($s in @($surfaces | Where-Object group -eq $g.id)) {
    W ('<a id="{0}"></a>' -f $s.id.ToLower())
    W "### $($s.id) $dot $($s.name)"
    W
    W "_Today:_ $($s.today)"
    W
    W $headers[$s.id]
    W
    $p = @($rows | Where-Object primary -eq $s.id)
    foreach ($section in @(
        @{ kind = 'current'; title = 'Built today'; col = 'Where today' },
        @{ kind = 'backend'; title = 'Built on the server, no screen yet'; col = 'Where today' },
        @{ kind = 'future'; title = 'Planned'; col = 'Issue' })) {
      $set = @($p | Where-Object { (Kind $_) -eq $section.kind })
      if (-not $set.Count) { continue }
      W "**$($section.title)** ($($set.Count))"
      W
      W "| Ref | Feature | Who | $($section.col) | States, variants, notes |"
      W '|---|---|---|---|---|'
      foreach ($r in $set) {
        $parts = @()
        if ($r.states) { $parts += (Cell $r.states) }
        if ($r.secondary.Count) { $parts += "also: $($r.secondary -join ', ')" }
        if ($r.decision) { $parts += "**placement:** $(Cell $r.decision)" }
        W ("| {0} | {1} | {2} | {3} | {4} |" -f $r.ref, (Cell $r.feature), (Cell $r.who), (Cell $r.today), ($parts -join " $dot "))
      }
      W
    }
    $sec = @($rows | Where-Object { $_.secondary -contains $s.id })
    if ($sec.Count) {
      W ("**Also shown or reached here** ({0}): {1}" -f $sec.Count, (($sec | ForEach-Object { "$($_.ref) ($($_.primary))" }) -join ', '))
      W
    }
    if (-not $p.Count -and -not $sec.Count) { W '_No features are placed here yet._'; W }
  }
}

W (Get-Content (Join-Path $Here 'appendix.md') -Raw -Encoding utf8).TrimEnd()
W
W '## Coverage check'
W
W 'Generated from the ledgers when this file was built. Every row must be placed on a known surface or the build fails, so a mismatch here means a ledger changed without a rebuild.'
W
W '| Sweep | Rows | Placed |'
W '|---|---:|---:|'
foreach ($grp in ($rows | Group-Object ledger | Sort-Object Name)) {
  W ("| {0} | {1} | {2} |" -f $grp.Name, $grp.Count, @($grp.Group | Where-Object { $known.ContainsKey($_.primary) }).Count)
}
W ("| **Total** | **{0}** | **{1}** |" -f $rows.Count, @($rows | Where-Object { $known.ContainsKey($_.primary) }).Count)
W
$empty = @($surfaces | Where-Object { $sid = $_.id; -not @($rows | Where-Object { $_.primary -eq $sid -or $_.secondary -contains $sid }).Count })
W ('Surfaces with nothing placed on them yet: ' + $(if ($empty.Count) { $empty.id -join ', ' } else { 'none' }) + '. Each says why in its summary.')

$out = Join-Path $root 'CATALOGUE.md'
[IO.File]::WriteAllText($out, $sb.ToString().Replace("`r`n", "`n"), (New-Object Text.UTF8Encoding $false))
"wrote ${out}: $($rows.Count) rows on $($surfaces.Count) surfaces"
