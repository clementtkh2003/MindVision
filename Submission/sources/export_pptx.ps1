param($in, $pdf, $png, $pxw = 2480)
# Opens the poster read-only in PowerPoint, reports text that overflows its box, exports PDF and PNG.
$app = New-Object -ComObject PowerPoint.Application
try {
    $p = $app.Presentations.Open($in, -1, 0, 0)   # ReadOnly, Untitled=false, WithWindow=false
    $s = $p.Slides.Item(1)
    foreach ($sh in $s.Shapes) {
        if ($sh.HasTextFrame -eq -1 -and $sh.TextFrame.HasText -eq -1) {
            $bh = $sh.TextFrame.TextRange.BoundHeight
            $diff = [math]::Round(($bh - $sh.Height) / 28.3465, 2)
            $lines = $sh.TextFrame.TextRange.Lines().Count
            "{0,-34} box {1,6:N2} cm  text {2,6:N2} cm  diff {3,5:N2}  lines {4}" -f $sh.Name, ($sh.Height / 28.3465), ($bh / 28.3465), $diff, $sh.TextFrame.TextRange.Paragraphs().Count
        }
    }
    $p.SaveAs($pdf, 32)
    $ratio = $p.PageSetup.SlideHeight / $p.PageSetup.SlideWidth
    $s.Export($png, 'PNG', $pxw, [int]($pxw * $ratio))
    $p.Close()
    "exported"
} finally {
    $app.Quit()
}
