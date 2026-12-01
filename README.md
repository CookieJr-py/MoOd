# Molecular Odyssey

**A chemistry text adventure for the terminal. Start as a Hydrogen molecule and gather the ingredients of life.**

You are H₂, drifting in the Quantum Void. Collect molecules, perform chemical and nuclear reactions and fight your way past antimatter, dark matter and crystals.

```
======================================================================
📍 Energy Well
======================================================================
    A pulsing source of energy radiates warmth. You see an Energy
    Producer standing in the corner.

🧬 You are: Hydrogen Gas (H₂)
   State: GAS
   ✨ flammable, very light

🔧 APPARATUS AVAILABLE:
   • Energy Producer
     A complex apparatus that can produce Energy. The nightmare of
     every physicist.
      Required: C

👁️  You observe: ⚡ energy (4)

➤
```

### Requirements

- Python 3.6 or newer
- A terminal that can display Unicode and emoji
- No third-party packages

### Getting started

```bash
python3 molecular_odyssey.py
```
See **Manual.pdf** for all game features, commands, a list of all possible reactions and a full world map.

### Goal

Collect all 32 key molecules: water, glucose, deoxyribose, ATP, chlorophyll a, heme, urea, POPC, the four DNA bases and all 20 proteinogenic amino acids.

### Saving

`save` writes `molecular_odyssey_save.json` to the folder you started the game from. There is one save slot, and saving again overwrites it. Quitting does not save automatically.

### A note on the science

The reactions are inspired by real chemistry and physics, but simplified for gameplay. Please don't use this game as a lab manual.

## License

© 2025 Leon Völcker. All rights reserved
