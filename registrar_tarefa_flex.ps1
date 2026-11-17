# Cria a tarefa "Worker FLEX" no Agendador de Tarefas (rodar UMA vez, na maquina
# dedicada, logado com o usuario que fica conectado la - sem precisar de admin).
#
# - "Somente quando o usuario estiver conectado" (Interactive): o pywinauto
#   precisa da area de trabalho de verdade; "executar estando ou nao conectado"
#   NAO funciona pra automacao de tela.
# - Liga seg-sex 05:55 e sabado 04:55 (5 min antes, pro Flex abrir com calma).
#   Quem ENCERRA e o proprio worker (RESPEITAR_HORARIO=true no .env): ele para
#   quando passa do horario de recebimento e nao sobra nada pro FLEX (pode ir ate ~4h depois, a janela de IDADE_MAXIMA_ROMANEIO_HORAS). O limite de 22h abaixo e so
#   uma rede de seguranca.
$raiz   = Split-Path -Parent $MyInvocation.MyCommand.Path
$acao   = New-ScheduledTaskAction -Execute (Join-Path $raiz "iniciar_worker_flex.bat") -WorkingDirectory $raiz
$semana = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At 05:55
$sabado = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Saturday -At 04:55
# Tambem inicia ao fazer login (ex: depois de reiniciar a maquina no meio do
# expediente) - 1 min de espera pra area de trabalho e as unidades de rede
# carregarem. Fora do horario o worker se encerra sozinho, entao e seguro.
$login  = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$login.Delay = "PT1M"
$config = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Hours 22) `
            -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
$quem   = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive
Register-ScheduledTask -TaskName "Worker FLEX" -Action $acao -Trigger $semana,$sabado,$login `
    -Settings $config -Principal $quem -Force
Write-Host "Tarefa 'Worker FLEX' criada. Teste agora com: Start-ScheduledTask -TaskName 'Worker FLEX'"
