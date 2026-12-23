@{
    # PSScriptAnalyzer's rules for the PowerShell scripts. Everything it knows applies, errors and warnings, but for:
    ExcludeRules = @(
        # install.ps1 talks to the user in a console window
        'PSAvoidUsingWriteHost'
    )
}
