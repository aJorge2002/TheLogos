<#
.SYNOPSIS
    Render the Logos mark (a lambda within a bronze circle) to assets\logos.ico.
    Uses only System.Drawing, which ships with Windows PowerShell. Re-run after design changes.
#>
param([string]$PreviewPng)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing

$obsidian = [System.Drawing.ColorTranslator]::FromHtml('#111111')
$bronze = [System.Drawing.ColorTranslator]::FromHtml('#B49B6A')
$ivory = [System.Drawing.ColorTranslator]::FromHtml('#E8E2D5')

function New-MarkPng([int]$Size) {
    $s = $Size / 64.0  # the mark is designed on a 64-unit grid (see frontend/public/favicon.svg)
    $bmp = New-Object System.Drawing.Bitmap $Size, $Size, ([System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $g.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality
    $g.Clear([System.Drawing.Color]::Transparent)

    # Rounded obsidian tile
    $r = [Math]::Max(2.0, 12 * $s)
    $path = New-Object System.Drawing.Drawing2D.GraphicsPath
    $w = $Size - 1
    $path.AddArc(0, 0, 2 * $r, 2 * $r, 180, 90)
    $path.AddArc($w - 2 * $r, 0, 2 * $r, 2 * $r, 270, 90)
    $path.AddArc($w - 2 * $r, $w - 2 * $r, 2 * $r, 2 * $r, 0, 90)
    $path.AddArc(0, $w - 2 * $r, 2 * $r, 2 * $r, 90, 90)
    $path.CloseFigure()
    $fill = New-Object System.Drawing.SolidBrush $obsidian
    $g.FillPath($fill, $path)

    # Bronze circle — kept at least one pixel wide so it survives at 16 px
    $ringWidth = [Math]::Max(1.0, 2.2 * $s)
    $ring = New-Object System.Drawing.Pen $bronze, $ringWidth
    $radius = 25 * $s
    $c = 32 * $s
    $g.DrawEllipse($ring, $c - $radius, $c - $radius, 2 * $radius, 2 * $radius)

    # Ivory lambda — proportionally heavier at small sizes for legibility
    $lambdaWidth = [Math]::Max(1.6, 4.2 * $s)
    $pen = New-Object System.Drawing.Pen $ivory, $lambdaWidth
    $pen.LineJoin = [System.Drawing.Drawing2D.LineJoin]::Miter
    $pen.StartCap = [System.Drawing.Drawing2D.LineCap]::Flat
    $pen.EndCap = [System.Drawing.Drawing2D.LineCap]::Flat
    $points = [System.Drawing.PointF[]]@(
        (New-Object System.Drawing.PointF (19 * $s), (46 * $s)),
        (New-Object System.Drawing.PointF (32 * $s), (17 * $s)),
        (New-Object System.Drawing.PointF (45 * $s), (46 * $s))
    )
    $g.DrawLines($pen, $points)

    $g.Dispose()
    $stream = New-Object System.IO.MemoryStream
    $bmp.Save($stream, [System.Drawing.Imaging.ImageFormat]::Png)
    $bmp.Dispose()
    return , $stream.ToArray()
}

$sizes = 16, 24, 32, 48, 64, 128, 256
$images = foreach ($size in $sizes) { , (New-MarkPng $size) }

# ICO container with PNG-compressed entries (supported since Windows Vista)
$out = Join-Path $PSScriptRoot 'logos.ico'
$fs = [System.IO.File]::Create($out)
$bw = New-Object System.IO.BinaryWriter $fs
$bw.Write([UInt16]0); $bw.Write([UInt16]1); $bw.Write([UInt16]$sizes.Count)
$offset = 6 + 16 * $sizes.Count
for ($i = 0; $i -lt $sizes.Count; $i++) {
    $dim = if ($sizes[$i] -ge 256) { 0 } else { $sizes[$i] }
    $bw.Write([byte]$dim); $bw.Write([byte]$dim); $bw.Write([byte]0); $bw.Write([byte]0)
    $bw.Write([UInt16]1); $bw.Write([UInt16]32)
    $bw.Write([UInt32]$images[$i].Length); $bw.Write([UInt32]$offset)
    $offset += $images[$i].Length
}
foreach ($png in $images) { $bw.Write($png) }
$bw.Close()
Write-Host "Wrote $out ($((Get-Item $out).Length) bytes, sizes: $($sizes -join ', '))"

if ($PreviewPng) {
    # Contact sheet of every size on a light and a dark strip, for checking legibility.
    $sheet = New-Object System.Drawing.Bitmap 760, 300
    $g = [System.Drawing.Graphics]::FromImage($sheet)
    $g.Clear([System.Drawing.Color]::FromArgb(243, 243, 243))
    $g.FillRectangle((New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(32, 32, 32))), 0, 150, 760, 150)
    $x = 10
    for ($i = 0; $i -lt $sizes.Count; $i++) {
        $img = [System.Drawing.Image]::FromStream((New-Object System.IO.MemoryStream (, $images[$i])))
        $d = [Math]::Min($sizes[$i], 140)  # larger sizes are shown scaled down, square
        $top = 75 - [int]($d / 2)
        $g.DrawImage($img, $x, $top, $d, $d)
        $g.DrawImage($img, $x, 150 + $top, $d, $d)
        $x += $d + 20
    }
    $g.Dispose()
    $sheet.Save($PreviewPng, [System.Drawing.Imaging.ImageFormat]::Png)
    $sheet.Dispose()
}
