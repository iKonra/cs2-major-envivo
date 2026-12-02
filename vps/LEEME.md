# Robot en vivo en una VPS

Lee 1xBet (rondas, mapas, cuotas) y bo3.gg (economía ronda por ronda) y lo manda a la página
https://ikonra.github.io/cs2-major-envivo/ por un canal de ntfy.sh. Corre 24/7:
cada 8 s cuando hay partidos del Major en vivo o por empezar (40 min antes), cada 2 min si no.

**Consumo:** un proceso de Python sin dependencias, unos 15 MB de RAM, casi nada de CPU,
y unos pocos MB de red por día de partidos. Le puse un tope de 80 MB y 20 % de CPU.

## Instalar (Linux con systemd: Ubuntu, Debian, Rocky, etc.)

```bash
git clone https://github.com/iKonra/cs2-major-envivo.git
cd cs2-major-envivo
sudo bash vps/instalar.sh
```

Lo primero que hace es probar si la VPS llega a 1xBet. Si ves `"error": null`, anda.
Si ves un error de 1xBet, puede que bloquee el país o la IP de la VPS (ver abajo).

## Comandos

| Para | Comando |
|---|---|
| Ver qué está haciendo | `journalctl -u cs2-envivo -f` |
| Reiniciar | `sudo systemctl restart cs2-envivo` |
| Actualizar | `git pull && sudo bash vps/instalar.sh` |
| Publicar el archivo en vivo por nginx (sin límites de ntfy) | `sudo bash vps/instalar.sh nginx /etc/nginx/sites-enabled/SITIO` |
| Desinstalar | `sudo bash vps/instalar.sh desinstalar` |

## Si 1xBet no responde desde la VPS

- **Cambió de dominio:** editá `XBET_DOMAIN` en `/etc/systemd/system/cs2-envivo.service`,
  después `sudo systemctl daemon-reload && sudo systemctl restart cs2-envivo`.
- **Bloquea la IP o el país de la VPS:** la economía de bo3.gg sigue llegando igual; para 1xBet
  usá `Transmitir en vivo.bat` desde tu PC durante los partidos.

## Sin systemd (o con Docker)

```bash
nohup python3 -u relay.py --siempre > envivo.log 2>&1 &
# o:  docker run -d --restart=always --name cs2-envivo -v "$PWD/relay.py:/relay.py:ro" python:3.12-alpine python -u /relay.py --siempre
```
