"""Original sample readings included in each new library."""

from documents import block, section


def sample(identifier, title, author, cover, chapters):
    return {
        "id": identifier, "title": title, "author": author, "cover": cover,
        "kind": "sample", "source": "", "binary": None,
        "sections": [
            section(chapter, [block("p", paragraph) for paragraph in paragraphs])
            for chapter, paragraphs in chapters
        ],
    }


SAMPLES = [
    sample("the-quiet-between", "The Quiet Between", "Mara Ellis", "moon", [
        ("The road out", [
            "The road into the mountains narrowed just after the last house. A little farther on, the white paint in its center vanished altogether. I kept driving until the radio held only the sound of air moving through an empty room.",
            "At the pullout there was room for two cars, but mine was the only one. A row of posts marked the edge of the gravel. Beyond them the hills rose and fell in long uneven lines that seemed to go on until they met the moon.",
            "I had brought a wool coat, a folded map, water in a blue enamel bottle, and the kind of notebook that stays open on its own. I left everything but the water in the car. A twig snapped somewhere close enough to hear and far enough away to remain a mystery.",
            "For most of the day I had been answering questions. Some were written and some spoken. I tried answering one now, silently, and found that I could leave the answer half formed. In that small experiment the woods did nothing at all.",
        ]),
        ("A long way to listen", [
            "By the time the trail tilted into the trees, I could no longer see the road. The silence came in layers. First the engine fell away, then the ticking gravel under my boots gave way to needles. Somewhere below, the creek moved at a pace I couldn’t see.",
            "There was a bench at the bend, built from a single pale board. Its surface still held the warmth of daylight. I sat until I began to make out the texture of the woods around me, the small sounds I had been walking past.",
            "A moth brushed the back of my hand. From across the ravine came three soft notes, then a pause long enough that the next note felt like the start of something new. I tried to remember the names of birds and could not. There was a pleasure in listening without putting a name to what I heard.",
            "Above the ridge a thin moon lifted through the clouds. It caught first in the opening between two pines, and then in a dozen little windows of sky. I moved to the edge of the bench, where the light fell in a brighter patch, and waited for my eyes to adjust.",
            "The trail map had been printed in green ink. With the last of the light I would have made out the colored lines just fine, but the little place names would already have disappeared. I thought about what it meant to know exactly where you were, then looked up at the hills and tried to hold their shapes in my head.",
            "When I finally walked back, I kept my hands out of my pockets. The leaves at the edge of the path were wet. Once, I heard a car on the road, and the sound passed through the trees in a long arc before falling away on the other side.",
        ]),
        ("The hours after dusk", [
            "Back at the pullout the temperature had dropped. I put on the coat, spread the map across the hood, and traced the trail with my finger. The bend with the bench was close enough to the road that I could cover the whole distance under the pad of my thumb.",
            "The notebook was where I had left it. I opened it to the middle and wrote the date after a long blank stretch. Then I described the bench, the moth, the first breath of warm air when I opened the door. The ordinary details seemed worth getting right.",
            "Later I drove as far as the paved road and pulled over once more. In the rearview mirror, the lights of the road ended at a curve. Under the headlights, the first house was just beginning to come into view.",
        ]),
        ("A place to return", [
            "In the morning the notebook lay at the end of my kitchen table. I stood there in my socks while the kettle began to rattle. Daylight filled the room and I read the three sentences I had written in the car.",
            "I took the map out of my coat and folded it along a fresh crease. In summer the creek would be lower. By the end of autumn there might be snow around the posts. I put it in the front pocket of my bag, where I would find it on a day when I had somewhere else to go.",
            "The tea had gone a shade darker than I wanted it. I opened the window, and the bare branches outside crossed briefly in the wind before settling again.",
        ]),
    ]),
    sample("the-architecture-of-light", "The Architecture of Light", "Jonah Vale", "arch", [
        ("The east-facing court", [
            "At eight in the morning the courtyard was mostly shadow. Sunlight crossed the upper floor and marked out a small rectangle of colored plaster. The rooms on the eastern side were still cool.",
            "By eleven the rectangle had fallen down the wall. It met the sill of a closed window, went briefly white, and continued to the floor in the shape of the arch.",
            "Someone had set a chair by the stair. Every afternoon, a woman brought it forward into the light and shelled peas there. In winter she moved the chair halfway across the court.",
        ]),
        ("Drawn in shadow", [
            "The first sketches of the building were drawn at one scale, with nothing inside to suggest a time of day. Later the builder returned to draw the ledges. Each ledge had enough depth to keep the glass shaded at midday in July.",
            "You could test the idea with a piece of card, a ruler, and a lamp. Its success in the courtyard still depended on a handful of smaller choices, including the direction of the steps and the length of the passage between the rooms.",
            "When the lamps came on at dusk, the passage looked longer. A wall that had been golden for much of the afternoon was suddenly rose. From the street, only the light above the door showed.",
        ]),
    ]),
    sample("the-shape-of-waterways", "The Shape of Waterways", "Iris Chen", "river", [
        ("An old channel", [
            "On a photograph of the floodplain, the river was a dark thread with two pale arcs beside it. The arcs were former channels, now marked by pools and a line of trees whose roots stayed wet beyond the end of spring.",
            "We walked across the nearest arc. To someone on the ground its shape was nearly invisible. A small drop in the grass was enough to make water collect under the willow branches after a storm.",
            "Upstream, people measured the river from a quiet bend in the road. A plate on the bridge held the date of the highest flood they had recorded there. The writing was still sharp, but the lower bolts had rusted.",
        ]),
        ("The river after rain", [
            "We returned on the day after a storm and heard branches moving against the bridge. A whole bank of gravel had shifted toward the outer curve.",
            "By the end of summer grass would grow in the new gravel. We marked the bank on the photograph and wrote the date beside the line.",
        ]),
    ]),
    sample("a-practice-of-noticing", "A Practice of Noticing", "Nina Patel", "sun", [
        ("At the window", [
            "For one week I put a sheet of paper beside the window and wrote down one sight from it every morning. On Monday, someone carried a yellow laundry basket through the alley. On Tuesday, a dark puddle showed me an upstairs window I had never noticed.",
            "On Wednesday I ran out before I remembered the paper. At the bus stop there were four pigeons walking together in one direction, all of them below the curb. I wrote that down when I got back.",
            "By the weekend there was enough on the sheet to recall each day in some detail. The things I chose were ordinary, visible from the same familiar window if I looked for long enough.",
        ]),
        ("The blank side", [
            "I turned the sheet over on Monday. Beside the window, a cobweb held the shell of a seed from the tree outside. I drew it in the upper corner and left room below.",
            "At the end of the second week I put both sides under a large magnet on the fridge. My neighbor dropped by and pointed to the drawing of the seed. He knew that tree because his mother had planted one in their old yard.",
        ]),
    ]),
]
