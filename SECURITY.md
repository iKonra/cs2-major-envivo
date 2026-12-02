# Política de seguridad

## Versiones con soporte

El proyecto no tiene versiones numeradas: solo se mantiene la rama `main`.

| Parte | Con soporte |
| ----- | ----------- |
| Página (`index.html`, en GitHub Pages) — rama `main` | :white_check_mark: |
| Robot en vivo (`relay.py` + `vps/instalar.sh`) — rama `main` | :white_check_mark: |
| Copias viejas o forks | :x: |

Para actualizar el robot en la VPS: `git pull && sudo bash vps/instalar.sh`.

## Qué cubre

- **Página:** muestra datos que llegan del robot. Los trata como texto (nunca como HTML o código)
  y no pide ni guarda datos personales, contraseñas ni datos de pago.
- **Robot:** solo *lee* datos públicos de 1xBet y bo3.gg y los publica en un canal de ntfy.sh.
  No tiene credenciales, no apuesta y no expone puertos. En la VPS corre como usuario sin privilegios
  (`cs2envivo`), con sistema de archivos de solo lectura y límites de memoria y CPU (ver `vps/instalar.sh`).

## Límites conocidos

- **El canal de ntfy.sh es público.** Su nombre está en el código de la página, así que cualquiera que
  lo lea podría publicar datos falsos (marcadores o cuotas) que la página mostraría. Las cifras en vivo
  son orientativas: confirmá siempre la cuota en el bot o en 1xBet antes de apostar.
- **Fuentes de terceros:** si 1xBet o bo3.gg cambian sus datos, la página puede mostrar información
  vieja o incompleta.
- **No es consejo financiero.** Es una herramienta informativa para predicciones con puntos.

## Cómo reportar una vulnerabilidad

- Si GitHub lo tiene habilitado, usá **Security → Report a vulnerability** en este repositorio
  (reporte privado). Si no aparece, abrí un *issue* con el título "Seguridad" **sin** detalles técnicos
  y te contacto para seguir por privado.
- Incluí qué parte afecta (página o robot), cómo reproducirlo y qué impacto tiene.
- Respuesta: primer contacto en hasta 7 días. Si se confirma, la corrección sale en `main` lo antes
  posible y se te avisa; si no se acepta, se explica por qué.
- Por favor, no publiques el problema ni lo uses contra la página o los usuarios mientras se corrige.
