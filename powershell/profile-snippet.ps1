# clawdtron: PowerShell 7 profile snippet. Paste into $PROFILE (or dot-source this file).

# UTF-8 in and out, so CJK text and box-drawing characters survive pipes.
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
chcp 65001 | Out-Null

# Prompt: the two-line oh-my-posh theme from this repo. Change the path to where you put it.
$PoshConfig = Join-Path $HOME ".config\oh-my-posh\clawdtron.omp.json"
if ((Get-Command oh-my-posh -ErrorAction SilentlyContinue) -and (Test-Path $PoshConfig)) {
    oh-my-posh init pwsh --config $PoshConfig | Invoke-Expression
}

# Grey inline suggestions from history (Right arrow or End accepts),
# and Up/Down search history by what you've already typed.
if ((Get-Module -ListAvailable PSReadLine) -and $Host.UI.SupportsVirtualTerminal -and -not [Console]::IsOutputRedirected) {
    Set-PSReadLineOption -PredictionSource History -PredictionViewStyle InlineView
    Set-PSReadLineOption -HistorySearchCursorMovesToEnd
    Set-PSReadLineKeyHandler -Key UpArrow -Function HistorySearchBackward
    Set-PSReadLineKeyHandler -Key DownArrow -Function HistorySearchForward
}
