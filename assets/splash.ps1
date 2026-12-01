<#
.SYNOPSIS
    Desktop opening sequence for The Logos: a frameless window that floats on the desktop
    while the server starts (in the spirit of a classic application splash screen).

.DESCRIPTION
    A native WPF rendition of the in-app opening sequence (frontend/src/components/Splash.tsx):
    the bronze circle draws, Euclid's inscribed hexagon and an astrolabe with Greek numerals
    appear, circuit traces grow and carry a pulse, the lambda is inscribed, and the word
    resolves out of Greek letters and binary.

    The splash closes once the animation has played AND the server answers -HealthUrl (or
    after -MaxWaitSeconds). Click it or press any key to dismiss it early. It is skipped when
    Windows animations are turned off. Any failure exits quietly: startup never depends on it.

.PARAMETER HealthUrl
    Endpoint polled to know when The Logos is ready.

.PARAMETER NoWait
    Close after the animation without waiting for the server.

.PARAMETER CaptureDir
    Development aid: save PNG frames of the sequence into this folder.
#>
param(
    [string]$HealthUrl = 'http://127.0.0.1:8000/api/health',
    [int]$MaxWaitSeconds = 90,
    [switch]$NoWait,
    [string]$CaptureDir
)

$ErrorActionPreference = 'Stop'
$LogFile = Join-Path $env:TEMP 'logos-splash.log'

try {
    Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase, System.Net.Http

    if (-not $CaptureDir -and -not [System.Windows.SystemParameters]::ClientAreaAnimation) { exit 0 }

    # --- palette and helpers ------------------------------------------------------------
    function New-Brush([string]$Hex, [double]$Opacity = 1) {
        $brush = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.ColorConverter]::ConvertFromString($Hex))
        $brush.Opacity = $Opacity
        return $brush
    }
    $Obsidian = '#111111'; $Bronze = '#B49B6A'; $BronzeBright = '#C9B17F'; $Ivory = '#E8E2D5'; $Muted = '#8F897E'

    $script:Pending = New-Object System.Collections.ArrayList  # animations started on first render

    function Ms([double]$Value) { [TimeSpan]::FromMilliseconds($Value) }
    function New-Ease([string]$Kind = 'Cubic', [string]$Mode = 'EaseInOut') {
        $ease = switch ($Kind) {
            'Back' { $e = New-Object System.Windows.Media.Animation.BackEase; $e.Amplitude = 0.6; $e }
            default { New-Object System.Windows.Media.Animation.CubicEase }
        }
        $ease.EasingMode = $Mode
        return $ease
    }
    function Add-Animation($Target, $Property, [double]$From, [double]$To, [double]$Delay, [double]$Duration, $Ease) {
        $Target.SetValue($Property, $From)  # hold the starting value until the animation begins
        $anim = New-Object System.Windows.Media.Animation.DoubleAnimation
        $anim.From = $From; $anim.To = $To
        $anim.BeginTime = Ms $Delay
        $anim.Duration = New-Object System.Windows.Duration (Ms $Duration)
        if ($Ease) { $anim.EasingFunction = $Ease }
        [void]$script:Pending.Add(@($Target, $Property, $anim))
    }
    function Add-ColorAnimation($Brush, [string]$From, [string]$To, [double]$Delay, [double]$Duration) {
        $anim = New-Object System.Windows.Media.Animation.ColorAnimation
        $anim.From = [System.Windows.Media.ColorConverter]::ConvertFromString($From)
        $anim.To = [System.Windows.Media.ColorConverter]::ConvertFromString($To)
        $anim.BeginTime = Ms $Delay
        $anim.Duration = New-Object System.Windows.Duration (Ms $Duration)
        [void]$script:Pending.Add(@($Brush, [System.Windows.Media.SolidColorBrush]::ColorProperty, $anim))
    }

    # A stroke that draws itself. WPF dash lengths are in multiples of the stroke thickness.
    function New-DrawnStroke([string]$Data, $Brush, [double]$Thickness, [double]$Length, [double]$Delay, [double]$Duration, [string]$Join = 'Miter') {
        $path = New-Object System.Windows.Shapes.Path
        $path.Data = [System.Windows.Media.Geometry]::Parse($Data)
        $path.Stroke = $Brush
        $path.StrokeThickness = $Thickness
        $path.StrokeLineJoin = $Join
        $units = $Length / $Thickness + 1
        $path.StrokeDashArray = [System.Windows.Media.DoubleCollection]::Parse("$units $units")
        Add-Animation $path ([System.Windows.Shapes.Shape]::StrokeDashOffsetProperty) $units 0 $Delay $Duration (New-Ease)
        return $path
    }

    function Get-PathLength([double[][]]$Points) {
        $total = 0.0
        for ($i = 1; $i -lt $Points.Count; $i++) {
            $dx = $Points[$i][0] - $Points[$i - 1][0]; $dy = $Points[$i][1] - $Points[$i - 1][1]
            $total += [Math]::Sqrt($dx * $dx + $dy * $dy)
        }
        return $total
    }
    function Format-Path([double[][]]$Points) {
        $parts = for ($i = 0; $i -lt $Points.Count; $i++) {
            $cmd = if ($i -eq 0) { 'M' } else { 'L' }
            '{0}{1},{2}' -f $cmd, $Points[$i][0].ToString('0.0', [Globalization.CultureInfo]::InvariantCulture), $Points[$i][1].ToString('0.0', [Globalization.CultureInfo]::InvariantCulture)
        }
        return ($parts -join ' ')
    }

    # --- geometry (440 x 440 canvas, centre 220,220 — identical to the web version) -----
    $C = 220.0; $R = 110.0; $Ring = 150.0
    function Polar([double]$Radius, [double]$Degrees) {
        $a = $Degrees * [Math]::PI / 180
        return , @(($C + $Radius * [Math]::Cos($a)), ($C + $Radius * [Math]::Sin($a)))
    }

    $canvas = New-Object System.Windows.Controls.Canvas
    $canvas.Width = 440; $canvas.Height = 440

    # Astrolabe: rims, minor and major ticks, Greek numerals; fades in while turning into place.
    $astrolabe = New-Object System.Windows.Controls.Canvas
    $astrolabe.Width = 440; $astrolabe.Height = 440
    function Add-Ring([double]$Radius, $Brush, [double]$Thickness, [string]$Dashes) {
        $ring = New-Object System.Windows.Shapes.Ellipse
        $ring.Width = 2 * $Radius; $ring.Height = 2 * $Radius
        $ring.Stroke = $Brush; $ring.StrokeThickness = $Thickness
        if ($Dashes) { $ring.StrokeDashArray = [System.Windows.Media.DoubleCollection]::Parse($Dashes) }
        [System.Windows.Controls.Canvas]::SetLeft($ring, $C - $Radius)
        [System.Windows.Controls.Canvas]::SetTop($ring, $C - $Radius)
        [void]$astrolabe.Children.Add($ring)
    }
    Add-Ring ($Ring - 8) (New-Brush $Bronze 0.35) 0.8 $null
    Add-Ring ($Ring + 8) (New-Brush $Bronze 0.35) 0.8 $null
    $minorPeriod = 2 * [Math]::PI * $Ring / 72 / 6     # 72 ticks, thickness 6
    Add-Ring $Ring (New-Brush $Bronze 0.5) 6 ("{0} {1}" -f (0.9 / 6).ToString([Globalization.CultureInfo]::InvariantCulture), ($minorPeriod - 0.9 / 6).ToString([Globalization.CultureInfo]::InvariantCulture))
    # 12 major ticks drawn explicitly, so each sits exactly on its numeral's bearing.
    for ($i = 0; $i -lt 12; $i++) {
        $inner = Polar ($Ring - 7.5) ($i * 30 - 90)
        $outer = Polar ($Ring + 7.5) ($i * 30 - 90)
        $tick = New-Object System.Windows.Shapes.Line
        $tick.X1 = $inner[0]; $tick.Y1 = $inner[1]; $tick.X2 = $outer[0]; $tick.Y2 = $outer[1]
        $tick.Stroke = New-Brush $Bronze 0.8; $tick.StrokeThickness = 1.6
        [void]$astrolabe.Children.Add($tick)
    }

    $numerals = 'Α', 'Β', 'Γ', 'Δ', 'Ε', 'Ϛ', 'Ζ', 'Η', 'Θ', 'Ι', 'ΙΑ', 'ΙΒ'
    for ($i = 0; $i -lt 12; $i++) {
        $p = Polar 129 ($i * 30 - 90)
        $label = New-Object System.Windows.Controls.TextBlock
        $label.Text = $numerals[$i]
        $label.FontFamily = 'Palatino Linotype'; $label.FontSize = 10
        $label.Foreground = New-Brush $Muted
        $label.Width = 32; $label.TextAlignment = 'Center'
        [System.Windows.Controls.Canvas]::SetLeft($label, $p[0] - 16)
        [System.Windows.Controls.Canvas]::SetTop($label, $p[1] - 7)
        [void]$astrolabe.Children.Add($label)
    }
    $turn = New-Object System.Windows.Media.RotateTransform -ArgumentList 0, $C, $C
    $astrolabe.RenderTransform = $turn
    Add-Animation $turn ([System.Windows.Media.RotateTransform]::AngleProperty) -24 0 0 3400 (New-Ease 'Cubic' 'EaseOut')
    Add-Animation $astrolabe ([System.Windows.UIElement]::OpacityProperty) 0 1 250 900 $null
    [void]$canvas.Children.Add($astrolabe)

    # Euclid IV.15: the hexagon inscribed in the circle, and its three diameters.
    $construction = New-Object System.Windows.Controls.Canvas
    $hexagon = for ($i = 0; $i -lt 6; $i++) { , (Polar $R ($i * 60 - 90)) }
    $lines = @()
    for ($i = 0; $i -lt 6; $i++) { $lines += , @($hexagon[$i], $hexagon[($i + 1) % 6]) }
    for ($i = 0; $i -lt 3; $i++) { $lines += , @($hexagon[$i], $hexagon[$i + 3]) }
    for ($i = 0; $i -lt $lines.Count; $i++) {
        $pts = [double[][]]$lines[$i]
        [void]$construction.Children.Add((New-DrawnStroke (Format-Path $pts) (New-Brush $Bronze) 0.9 (Get-PathLength $pts) (300 + $i * 70) 700))
    }
    Add-Animation $construction ([System.Windows.UIElement]::OpacityProperty) 0.3 0.1 2000 1200 $null
    [void]$canvas.Children.Add($construction)

    # Circuit traces: radial from the astrolabe, then horizontally outward; nodes and pulses.
    $angles = -28, 18, 46, 152, 200, 226
    for ($i = 0; $i -lt $angles.Count; $i++) {
        $deg = $angles[$i]
        $p0 = Polar ($Ring + 9) $deg
        $p1 = Polar ($Ring + 34) $deg
        $dir = if ([Math]::Cos($deg * [Math]::PI / 180) -ge 0) { 1 } else { -1 }
        $p2 = @(($p1[0] + $dir * 34), $p1[1])
        $pts = [double[][]]@($p0, $p1, $p2)
        $data = Format-Path $pts
        $length = Get-PathLength $pts
        [void]$canvas.Children.Add((New-DrawnStroke $data (New-Brush $Bronze) 1.4 $length (750 + $i * 70) 600 'Round'))

        # The pulse: one short bright dash that runs the length of the trace.
        $pulse = New-Object System.Windows.Shapes.Path
        $pulse.Data = [System.Windows.Media.Geometry]::Parse($data)
        $pulse.Stroke = New-Brush '#F3EEE4'; $pulse.StrokeThickness = 2.2
        $dash = 0.14 * $length / 2.2
        $pulse.StrokeDashArray = [System.Windows.Media.DoubleCollection]::Parse(("{0} {1}" -f $dash.ToString([Globalization.CultureInfo]::InvariantCulture), (2 * $length / 2.2).ToString([Globalization.CultureInfo]::InvariantCulture)))
        Add-Animation $pulse ([System.Windows.UIElement]::OpacityProperty) 0 1 (1500 + $i * 90) 1 $null
        Add-Animation $pulse ([System.Windows.Shapes.Shape]::StrokeDashOffsetProperty) $dash (-$length / 2.2) (1500 + $i * 90) 900 (New-Ease)
        [void]$canvas.Children.Add($pulse)

        $nodeFill = New-Brush $BronzeBright
        $node = New-Object System.Windows.Shapes.Ellipse
        $node.Width = 7.2; $node.Height = 7.2
        $node.Fill = $nodeFill; $node.Stroke = New-Brush $Bronze; $node.StrokeThickness = 1.4
        [System.Windows.Controls.Canvas]::SetLeft($node, $p2[0] - 3.6)
        [System.Windows.Controls.Canvas]::SetTop($node, $p2[1] - 3.6)
        $pop = New-Object System.Windows.Media.ScaleTransform -ArgumentList 0, 0, 3.6, 3.6
        $node.RenderTransform = $pop
        Add-Animation $pop ([System.Windows.Media.ScaleTransform]::ScaleXProperty) 0 1 (1250 + $i * 70) 500 (New-Ease 'Back' 'EaseOut')
        Add-Animation $pop ([System.Windows.Media.ScaleTransform]::ScaleYProperty) 0 1 (1250 + $i * 70) 500 (New-Ease 'Back' 'EaseOut')
        Add-ColorAnimation $nodeFill $BronzeBright $Obsidian (1550 + $i * 70) 400
        [void]$canvas.Children.Add($node)
    }

    # The mark: the circle of the cosmos (drawn from the top) and the inscribed lambda.
    $circleData = 'M220,110 A110,110 0 1 1 220,330 A110,110 0 1 1 220,110'
    [void]$canvas.Children.Add((New-DrawnStroke $circleData (New-Brush $Bronze) 2.6 (2 * [Math]::PI * $R) 0 1000))
    $lambda = [double[][]]@(@(162.8, 281.6), @(220, 149.6), @(277.2, 281.6))
    [void]$canvas.Children.Add((New-DrawnStroke (Format-Path $lambda) (New-Brush $Ivory) 10 (Get-PathLength $lambda) 1100 800))

    # --- window ---------------------------------------------------------------------------
    $view = New-Object System.Windows.Controls.Viewbox
    $view.Width = 380; $view.Height = 380
    $view.Child = $canvas

    $word = New-Object System.Windows.Controls.StackPanel
    $word.Orientation = 'Horizontal'; $word.HorizontalAlignment = 'Center'; $word.Margin = '0,6,0,0'
    $letters = @()
    for ($i = 0; $i -lt 5; $i++) {
        $letter = New-Object System.Windows.Controls.TextBlock
        $letter.Width = 46; $letter.Height = 50; $letter.TextAlignment = 'Center'
        $letter.FontFamily = 'Palatino Linotype'; $letter.FontSize = 38
        $letter.Foreground = New-Brush $Ivory
        $letters += $letter
        [void]$word.Children.Add($letter)
    }

    $motto = New-Object System.Windows.Controls.TextBlock
    $motto.Text = 'R E A S O N   ·   W I S D O M   ·   A C T I O N'
    $motto.FontFamily = 'Segoe UI'; $motto.FontSize = 10.5
    $motto.Foreground = New-Brush $Muted
    $motto.HorizontalAlignment = 'Center'; $motto.Margin = '0,4,0,0'
    Add-Animation $motto ([System.Windows.UIElement]::OpacityProperty) 0 1 2300 1000 (New-Ease 'Cubic' 'EaseOut')

    $status = New-Object System.Windows.Controls.TextBlock
    $status.Text = 'Awakening…'
    $status.FontFamily = 'Palatino Linotype'; $status.FontStyle = 'Italic'; $status.FontSize = 12
    $status.Foreground = New-Brush $Muted
    $status.HorizontalAlignment = 'Center'; $status.Margin = '0,14,0,0'
    $status.Opacity = 0

    $stack = New-Object System.Windows.Controls.StackPanel
    $stack.VerticalAlignment = 'Center'; $stack.Margin = '0,10,0,10'
    foreach ($child in $view, $word, $motto, $status) { [void]$stack.Children.Add($child) }

    $card = New-Object System.Windows.Controls.Border
    $card.CornerRadius = 26
    $card.Background = New-Brush $Obsidian
    $card.BorderBrush = New-Brush $Bronze 0.3
    $card.BorderThickness = 1
    $card.Margin = 28
    $card.Child = $stack
    $shadow = New-Object System.Windows.Media.Effects.DropShadowEffect
    $shadow.BlurRadius = 36; $shadow.ShadowDepth = 0; $shadow.Opacity = 0.65; $shadow.Color = [System.Windows.Media.Colors]::Black
    $card.Effect = $shadow
    $cardScale = New-Object System.Windows.Media.ScaleTransform -ArgumentList 1, 1
    $card.RenderTransformOrigin = '0.5,0.5'
    $card.RenderTransform = $cardScale
    Add-Animation $card ([System.Windows.UIElement]::OpacityProperty) 0 1 0 350 $null
    Add-Animation $cardScale ([System.Windows.Media.ScaleTransform]::ScaleXProperty) 0.96 1 0 500 (New-Ease 'Cubic' 'EaseOut')
    Add-Animation $cardScale ([System.Windows.Media.ScaleTransform]::ScaleYProperty) 0.96 1 0 500 (New-Ease 'Cubic' 'EaseOut')

    $window = New-Object System.Windows.Window
    $window.Title = 'The Logos'
    $window.WindowStyle = 'None'
    $window.AllowsTransparency = $true
    $window.Background = [System.Windows.Media.Brushes]::Transparent
    $window.ResizeMode = 'NoResize'
    $window.Topmost = $true
    $window.ShowInTaskbar = $false
    $window.WindowStartupLocation = 'CenterScreen'
    $window.Width = 500; $window.Height = 620
    $window.Cursor = [System.Windows.Input.Cursors]::Hand
    $window.Content = $card

    # --- timeline -------------------------------------------------------------------------
    $ExitAtMs = 3600
    $Word = 'ΛΟΓΟΣ'
    $Glyphs = 'ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩ01∴△'
    $random = New-Object System.Random
    $clock = New-Object System.Diagnostics.Stopwatch
    $script:Leaving = $false
    $script:Ready = [bool]$NoWait
    $script:Health = $null
    $http = New-Object System.Net.Http.HttpClient
    $http.Timeout = [TimeSpan]::FromSeconds(2)
    # Built explicitly: assigning from an if-expression would unroll it into a fixed-size array.
    $captures = $null
    if ($CaptureDir) {
        $captures = New-Object System.Collections.ArrayList
        [void]$captures.AddRange([int[]](500, 1300, 2100, 3000, 3700))
    }

    function Save-Frame([string]$Name) {
        $w = [int][Math]::Ceiling($window.ActualWidth); $h = [int][Math]::Ceiling($window.ActualHeight)
        $bitmap = New-Object System.Windows.Media.Imaging.RenderTargetBitmap -ArgumentList $w, $h, 96, 96, ([System.Windows.Media.PixelFormats]::Pbgra32)
        $bitmap.Render($card)
        $encoder = New-Object System.Windows.Media.Imaging.PngBitmapEncoder
        $encoder.Frames.Add([System.Windows.Media.Imaging.BitmapFrame]::Create($bitmap))
        $stream = [System.IO.File]::Create((Join-Path $CaptureDir $Name))
        $encoder.Save($stream); $stream.Close()
    }

    function Start-Leaving {
        if ($script:Leaving) { return }
        $script:Leaving = $true
        $fade = New-Object System.Windows.Media.Animation.DoubleAnimation -ArgumentList 1, 0, (New-Object System.Windows.Duration (Ms 500))
        $fade.add_Completed({ $window.Close() })
        $grow = New-Object System.Windows.Media.Animation.DoubleAnimation -ArgumentList 1, 1.04, (New-Object System.Windows.Duration (Ms 600))
        $cardScale.BeginAnimation([System.Windows.Media.ScaleTransform]::ScaleXProperty, $grow)
        $cardScale.BeginAnimation([System.Windows.Media.ScaleTransform]::ScaleYProperty, $grow)
        $window.BeginAnimation([System.Windows.UIElement]::OpacityProperty, $fade)
    }

    $timer = New-Object System.Windows.Threading.DispatcherTimer
    $timer.Interval = Ms 45
    $timer.add_Tick({
        $t = $clock.Elapsed.TotalMilliseconds

        # The word resolves out of Greek letters and binary, left to right.
        for ($i = 0; $i -lt 5; $i++) {
            if ($t -lt 1600 + $i * 60) { $letters[$i].Text = '' }
            elseif ($t -ge 1850 + $i * 110) { $letters[$i].Text = [string]$Word[$i] }
            else { $letters[$i].Text = [string]$Glyphs[$random.Next($Glyphs.Length)] }
        }

        # Readiness: poll without ever blocking the animation thread.
        if (-not $script:Ready) {
            if ($null -eq $script:Health) {
                $script:Health = $http.GetAsync($HealthUrl)
            } elseif ($script:Health.IsCompleted) {
                if (-not $script:Health.IsFaulted -and -not $script:Health.IsCanceled -and $script:Health.Result.IsSuccessStatusCode) {
                    $script:Ready = $true
                }
                $script:Health = $null
            }
        }

        if ($captures -and $captures.Count -gt 0 -and $t -ge $captures[0]) {
            Save-Frame ('splash-{0:0000}ms.png' -f $captures[0])
            $captures.RemoveAt(0)
        }

        if ($t -ge $ExitAtMs + 300 -and -not $script:Ready -and $status.Opacity -eq 0) {
            $status.BeginAnimation([System.Windows.UIElement]::OpacityProperty,
                (New-Object System.Windows.Media.Animation.DoubleAnimation -ArgumentList 0, 1, (New-Object System.Windows.Duration (Ms 600))))
        }
        $captured = (-not $captures) -or $captures.Count -eq 0
        if (-not $script:Leaving -and $captured -and (($t -ge $ExitAtMs -and $script:Ready) -or $t -ge $MaxWaitSeconds * 1000)) {
            Start-Leaving
        }
    })

    # Start every animation and the clock together on the first rendered frame.
    $window.add_ContentRendered({
        foreach ($entry in $script:Pending) { $entry[0].BeginAnimation($entry[1], $entry[2]) }
        $clock.Start()
        $timer.Start()
        $window.Activate() | Out-Null
    })
    $window.add_MouseLeftButtonDown({ Start-Leaving })
    $window.add_KeyDown({ Start-Leaving })
    $window.add_Closed({ $timer.Stop(); $http.Dispose() })

    [void]$window.ShowDialog()
}
catch {
    try { "$(Get-Date -Format s) $($_.Exception.Message) $($_.InvocationInfo.PositionMessage)" | Add-Content -Path $LogFile -Encoding UTF8 } catch {}
}
exit 0
