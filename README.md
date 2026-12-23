# AtmosBR

<img width="1901" height="889" alt="image" src="https://github.com/user-attachments/assets/aafdad07-fd62-4089-8912-a6310d19ce7c" />
<img width="1909" height="895" alt="image" src="https://github.com/user-attachments/assets/5cbdba3e-f865-4942-9b74-25b755681102" />

<img width="1378" height="756" alt="image" src="https://github.com/user-attachments/assets/474a387d-0f8e-45f7-be83-548472a95b91" />
<img width="892" height="781" alt="image" src="https://github.com/user-attachments/assets/fab9fe68-7f4c-43a1-8f6c-2843e9392f25" />


A atmosfera do Brasil em tempo real: nuvens, chuva, raios, vento, pressão, estações, aviões e navios num mapa escuro.
Funciona como página no navegador e como papel de parede animado do Windows.

## Como abrir no Windows

1. Instale o Python 3.10 ou mais novo, 64 bits, de python.org, marcando **Add python.exe to PATH**.
2. Extraia a pasta num lugar definitivo (por exemplo, Documentos) e abra `iniciar.bat`.
   Na primeira vez ele baixa as bibliotecas e leva alguns minutos.
3. A página abre em `http://127.0.0.1:8777`. O mapa se completa em cerca de 1 minuto.

Se o Windows avisar que o arquivo veio da internet, clique em **Mais informações › Executar assim mesmo**.

## Papel de parede

<img width="1895" height="1019" alt="image" src="https://github.com/user-attachments/assets/d27c9351-4319-4b96-ba9d-c847264e381e" />


No alto da página, abra **Papel de parede**:

- **Usar como plano de fundo** coloca o mapa atrás dos ícones. Usa o Edge ou o Chrome que já está no PC.
- **Iniciar junto com o Windows** liga e desliga o início automático. Não precisa de administrador.
- **Câmera**: local fixo, passeio por uma lista de lugares, deriva lenta ou caça-tempestade.
- **Monitor, quadros por segundo, resolução e escurecimento** ajustam o peso e a aparência.
- **Encerrar o AtmosBR** fecha tudo. Fechar a aba do navegador não encerra o programa.

O desenho para sozinho quando um programa cobre a tela. Para deixar mais leve, use 15 ou 24 quadros e resolução "Leve".
Se mudar a pasta de lugar, desligue e ligue de novo o início automático.

## Bolinhas das estações

- Verde: no prazo. Vermelha: passou da hora em que aquela rede deveria ter mandado o dado novo.
- **Vermelho após 1 min exato** usa a regra literal. Quase tudo fica vermelho, porque INMET e aeroportos publicam
  de hora em hora e o CEMADEN a cada 10 a 60 minutos.

## De onde vêm os dados

| Dado | Fonte | Ritmo da fonte |
|---|---|---|
| Nuvens | GOES-19 banda 13 (NOAA) | 10 min |
| Raios | GOES-19 GLM (NOAA) | 20 s |
| Vento em altitude | GOES-19 DMW (NOAA) e Open-Meteo | 1 h |
| Radares | RainViewer (mosaico) e INPE (por radar) | 10 min |
| Chuva medida | CEMADEN, INMET, Alerta Rio | 10 a 60 min |
| Chuva horária oficial | MERGE (INPE/CPTEC) | 1 h, com atraso |
| Estações | INMET via OGIMET, METAR, Alerta Rio, boias NDBC | 15 a 60 min |
| Estações amadoras | CWOP, APRS, Sensor.Community, openSenseMap | contínuo |
| Aviões | adsb.lol e adsb.fi | contínuo |
| Navios | APRS e NDBC; AIS com chave grátis do aisstream.io | contínuo |

O programa procura novidades a cada minuto ou menos, mas só baixa quando a fonte publica algo novo. Ele se identifica,
respeita o limite de cada site e espera quando um servidor pede. O RainViewer é liberado para uso pessoal e educacional.

## Como a chuva é calculada

Onde há radar, vale o radar, com o ruído removido pela temperatura das nuvens. Onde não há, a chuva é estimada pelo topo
frio da nuvem e pelos raios próximos, e corrigida pelos pluviômetros da região. É uma estimativa: não substitui
os avisos do INMET, do CEMADEN e da Defesa Civil.

## Outras opções

`python -m atmosbr --porta 9000` usa outra porta. `--rede` libera o acesso de outros aparelhos da sua rede.
Configurações e registro de erros ficam em `%LOCALAPPDATA%\AtmosBR`.
