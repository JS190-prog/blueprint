// The Node half of plantgen.py: search ProcThreeTree's catalog and write one preset as a .ptt file.
//   node plantgen.mjs <repo> find <words...>           -> JSON list of matching presets
//   node plantgen.mjs <repo> make <recipe.json> <out>  -> the .ptt, and one JSON line about it
import { readFileSync, writeFileSync } from 'node:fs'
import { pathToFileURL } from 'node:url'
import { join } from 'node:path'

const [repo, command, ...rest] = process.argv.slice(2)
const load = (file) => import(pathToFileURL(join(repo, file)).href)
const lib = await load('src/index.js')

if (command === 'find') {
  // every word has to be in the name, the botanical name or a tag (kind, region, habitat, trait)
  const words = rest.map((w) => w.toLowerCase())
  const hits = lib.assetCatalog.filter((r) => {
    const text = [r.name, r.botanicalName, r.kind, ...(r.tags ?? [])].join(' ').toLowerCase()
    return words.every((w) => text.includes(w))
  })
  console.log(
    JSON.stringify(
      hits.map((r) => ({
        name: r.name,
        botanical: r.botanicalName,
        kind: r.kind,
        height_m: r.height,
        variants: r.variants,
        regions: r.regions,
      })),
    ),
  )
} else if (command === 'make') {
  const { ptt } = await load('editor/engine-pack.js')
  const { profile = 'game', ...recipe } = JSON.parse(readFileSync(rest[0], 'utf8'))
  if (!['game', 'closeup'].includes(profile)) throw Error('profile is game or closeup')
  const detail = profile === 'game' ? 'balanced' : 'closeup'
  const full = lib.isRock(recipe.species)
    ? lib.createRock({ detail, ...recipe })
    : lib.createTree({ detail, ...recipe })
  // game: the mesh thinned to 12 %, as the project's own generator does for that profile
  const model = profile === 'game' ? lib.createMeshLOD(full, 0.12) : full
  const data = ptt(model, profile)
  writeFileSync(rest[1], data)
  console.log(JSON.stringify({ species: recipe.species, profile, bytes: data.length }))
} else {
  throw Error('find <words...> | make <recipe.json> <out.ptt>')
}
