param(
    [switch]$Yes,
    [switch]$ClearCache
)

$argsList = @()
if ($Yes) { $argsList += "--yes" }
if ($ClearCache) { $argsList += "--clear-cache" }
python scripts/reset_demo.py @argsList
