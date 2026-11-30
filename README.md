# Politicavs

Todo sobre políticos argentinos en una app para el celu: cómo vota cada diputado y senador, causas judiciales, noticias, Ejecutivo nacional y gobernadores.

**Web:** https://klasito7.github.io/politicavs/

## Qué hay
- **Votos:** actas nominales de Diputados y Senado desde 2025 (API pública [ArgentinaDatos](https://argentinadatos.com), que toma las actas oficiales). Presentismo, cuánto vota como su bloque, votos distintos a su bloque, comparar dos legisladores.
- **Causas verificadas** (`data/causas.json`): se cargan desde la app, siempre con fuente y estado procesal.
- **Señales judiciales:** titulares con palabras como “procesado”, “sobreseído”, “condena”. Automático: hay que verificarlas.
- **Noticias:** Google Noticias por persona, en tandas.
- **Ejecutivo y gobernadores** (`data/funcionarios.json`): cargados a mano, se corrigen desde la app.

## Robot
`.github/workflows/robot.yml` corre `robot/politicavs.py` cada 3 horas (y a mano desde Actions o desde ⚙ en la app). Si una fuente falla, conserva los datos anteriores.

## Editar desde el celu
⚙ → Conectar GitHub con un token *fine-grained* solo para este repo (Contents y Actions: read and write). La clave queda guardada en el celu.

Neutral por diseño: sin puntajes ni etiquetas, y los colores de los bloques son al azar.
