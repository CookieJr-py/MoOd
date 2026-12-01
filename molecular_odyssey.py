import sys
import time
import os
import json
from threading import Timer, Lock, RLock

class Molecule:
    """Represents a molecule or atom with its chemical properties"""
    def __init__(self, name, symbol, state, mass, description, properties=None):
        self.name = name
        self.symbol = symbol
        self.state = state  # 'gas', 'liquid', 'solid', 'plasma'
        self.mass = mass
        self.description = description
        self.properties = properties or []
    
class Player:
    """The player character - starts as H2 molecule"""
    def __init__(self):
        import copy
        self.current_form = copy.deepcopy(MOLECULES['H2'])
        self.inventory = []
        self.collected_molecules = set()
        self.optional_molecules = set()
        self.location = 'Void'
        self.energy = 0
        self.reveal_hidden_exit = False
        self.decay_timers ={}
        self.next_item_id = 0 # ID for tracking radioactive items
        self.silicon_atoms = 0
        self.discovered_commands = set()
        self.visited_locations = {'Void'}
        self.rooms_cleared = set()
        self.inventory_lock = RLock()
        self.min_damage = 1
        self.max_damage = 10
        self._pending_decay = False 
        self._pending_decay_item = None
        
    def add_to_inventory(self, item, announce=False):
        import copy
        item_copy = copy.deepcopy(item)
        with self.inventory_lock:    
            self.inventory.append(item_copy)
        if announce:
            print(f"\n[📦 ACQUIRED: {item.name} ({item.symbol})]")
    
    def change_form(self, new_molecule):
        import copy
        self.current_form = copy.deepcopy(new_molecule)
        print(f"\n*** You are now: {new_molecule.name} ({new_molecule.symbol}) ***")
        print(f"State: {new_molecule.state.upper()}")
        print(f"Properties: {', '.join(new_molecule.properties)}")

    def get_damage(self, min_damage, max_damage):
        import random
        return random.randint(min_damage, max_damage)

class Enemy:
    """Base class for enemies"""
    def __init__(self, name, description):
        self.name = name
        self.description = description
        self.defeated = False

class AntimatterEnemy(Enemy):
    """Antimatter enemy - requires specific matter to defeat"""
    def __init__(self, particle_type, symbol):
        super().__init__(f"Anti-{particle_type}", f"A particle of antimatter: {symbol}")
        self.particle_type = particle_type
        self.symbol = symbol
        self.required_matter = None  # Will be set based on particle_type
        
        # Map antimatter to required matter
        antimatter_map = {
            'Hydrogen': 'H',
            'Electron': 'e⁻',
            'Proton': 'H⁺',
            'Neutrino': 'v',
            'Neutron': 'n'
        }
        self.required_matter = antimatter_map.get(particle_type, 'H')

class DarkMatterEnemy(Enemy):
    """Dark matter enemy - requires energy to defeat"""
    def __init__(self, name, hp):
        super().__init__(name, "A mysterious dark matter entity")
        self.max_hp = hp
        self.current_hp = hp
    
    def take_damage(self, damage):
        """Apply damage and return True if defeated"""
        self.current_hp -= damage
        if self.current_hp <= 0:
            self.current_hp = 0
            self.defeated = True
            return True
        return False
    
    def get_hp_bar(self):
        """Return a visual HP bar"""
        bar_length = 20
        filled = int(bar_length * self.current_hp / self.max_hp)
        bar = '█' * filled + '░' * (bar_length - filled)
        return f"[{bar}] {self.current_hp}/{self.max_hp} HP"

class CrystalEnemy(Enemy):
    """Crystal lattice - highly ordered defensive structure that must be dissolved"""
    def __init__(self, name, lattice_strength, vulnerable_to=None):
        super().__init__(name, "A crystalline barrier blocking your path")
        self.lattice_strength = lattice_strength
        self.current_strength = lattice_strength

        # If specific vulnerabilities provided, use those
        # Otherwise, vulnerable to all acids
        if vulnerable_to == ['acids']:
            self.vulnerable_to = 'acids'
        elif vulnerable_to:
            self.vulnerable_to = vulnerable_to if isinstance(vulnerable_to, list) else [vulnerable_to]
        else:
            self.vulnerable_to = 'acids'  # Special flag meaning "any acid"

    def get_status(self):
        """Return status display"""
        bar_length = 20
        filled = int(bar_length * self.current_strength / self.lattice_strength)
        bar = '█' * filled + '░' * (bar_length - filled)
        return f"[{bar}] {self.current_strength}/{self.lattice_strength} Lattice Strength"

    def is_vulnerable_to(self, molecule_symbol):
        """Check if molecule can dissolve this crystal"""
        # If vulnerable to all acids, check if molecule is acidic
        if self.vulnerable_to == 'acids':
            if molecule_symbol in MOLECULES:
                props = [p.lower() for p in MOLECULES[molecule_symbol].properties]
                if 'amino acid' in props:      # never treat amino acids as crystal-dissolving acids
                    return False
                return any(p in ('acid', 'acidic', 'weak acid', 'strong acid', 'superacid')
                        for p in props)
            return False

        # Otherwise check specific vulnerability list
        return molecule_symbol in self.vulnerable_to

    def dissolve_with(self, molecule_symbol, molecule):
        """Try to dissolve crystal with molecule"""
        if self.is_vulnerable_to(molecule_symbol):
            # Calculate damage based on molecule properties
            damage = 5

            if hasattr(molecule, 'properties'):
                properties_lower = [p.lower() for p in molecule.properties]
                if any('strong acid' in p for p in properties_lower):
                    damage = 8
                elif any('superacid' in p for p in properties_lower):
                    damage = 20
                elif any('weak acid' in p for p in properties_lower):
                    damage = 3
                elif any('acidic' in p for p in properties_lower):
                    damage = 5

            self.current_strength -= damage

            if self.current_strength <= 0:
                self.current_strength = 0
                self.defeated = True
                return True, damage, f"{molecule_symbol} dissolves the crystal completely!"
            return False, damage, f"Crystal dissolving in {molecule_symbol}... {self.get_status()}"

        # Molecule doesn't work
        return False, 0, f"{molecule_symbol} has no effect on this crystal. Try another substance class!"

class RadioactiveItem:
    """Wrapper for radioactive items that need decay tracking"""
    def __init__(self, molecule, item_id, player_ref):
        self.molecule = molecule
        self.item_id = item_id
        self.player_ref = player_ref
        self.timer = None
        self.is_player_form = False
        self._is_decaying = False
        
    def start_decay_timer(self, remaining_time=None):
        """Start the decay countdown"""
        import time
        # Get half-life from properties
        half_life = None
        for prop in self.molecule.properties:
            if 'half_life:' in prop:
                half_life = int(prop.split(':')[1].strip())
                break
        
        if half_life:
            # Use remaining_time if provided
            time_to_decay = remaining_time if remaining_time is not None else half_life

            self.start_time = time.time()  # Track when timer started
            self.total_time = time_to_decay
            print(f"\n☢️ {self.molecule.name} is unstable! Decay timer started: {time_to_decay:.1f} seconds")
            self.timer = Timer(time_to_decay, self.decay)
            self.timer.daemon = True
            self.timer.start()

    def get_remaining_time(self):
        """Get remaining time until decay"""
        import time
        if self.timer and self.timer.is_alive():
            elapsed = time.time() - self.start_time
            remaining = self.total_time - elapsed
            return max(0, remaining)
        return 0

    def _safe_decay_wrapper(self):
        """Wrapper that ensures decay happens safely even during user input"""
        # Set a flag that decay is pending
        self.player_ref._pending_decay = True
        self.player_ref._pending_decay_item = self
        
        # Try to acquire lock with a timeout
        lock_acquired = self.player_ref.inventory_lock.acquire(blocking=True, timeout=2.0)
        
        if lock_acquired:
            try:
                self._perform_decay()
            finally:
                self.player_ref.inventory_lock.release()
                self.player_ref._pending_decay = False
                self.player_ref._pending_decay_item = None
        else:
            # If we couldn't get the lock, schedule the decay for the next game loop iteration
            # The game loop will check and process it
            pass

    def _perform_decay(self):
        """Actually perform the decay - must be called with lock held"""
        # Prevent multiple simultaneous decays of the same item
        if self._is_decaying:
            return
        self._is_decaying = True
        
        # Get decay product from properties
        decay_products = None
        for prop in self.molecule.properties:
            if 'decay_product:' in prop:
                decay_products_str = prop.split(':')[1].strip()
                decay_products = [p.strip() for p in decay_products_str.split(',')]
                break
        
        if not decay_products:
            self._is_decaying = False
            return
        
        print("\n" + "─" * 50) 
        print(f"\n☢️ ⚠️  RADIOACTIVE DECAY! ⚠️ ")
        print("─" * 50)
        print(f"   {self.molecule.name} has decayed into {', '.join(decay_products)}!")
        self.player_ref.energy += 1
        
        if self.player_ref.location == 'Radioactive_Realm' and WORLD[self.player_ref.location]['hidden_exits'] != {}:
            self.player_ref.reveal_hidden_exit = True
            discover_hidden_exits(self.player_ref)
            print("⭐ The radiation triggers a hidden switch. A secret door opens.")
            print(f"  (Type 'look' to see the new exit)")
    
        # Find the decay product molecules
        product_mols = []
        for product_key in decay_products:
            product_mol = None
            for key, mol in MOLECULES.items():
                if key == product_key:
                    product_mol = mol
                    break
            
            if product_mol:
                product_mols.append((product_key, product_mol))
            else:
                print(f"   (Decay product {product_key} not yet implemented)")
            
        if not product_mols:
            self._is_decaying = False
            return
        
        # Replace in inventory
        new_inv = []
        replaced = False
        
        for item in self.player_ref.inventory:
            if hasattr(item, 'item_id') and item.item_id == self.item_id and not replaced:
                # Replace this item with decay products
                for i, (product_key, product_mol) in enumerate(product_mols):
                    if 'radioactive' in product_mol.properties:
                        new_radioactive = RadioactiveItem(product_mol, self.player_ref.next_item_id, self.player_ref)
                        self.player_ref.next_item_id += 1
                        new_radioactive.start_decay_timer()
                        self.player_ref.decay_timers[new_radioactive.item_id] = new_radioactive
                        new_inv.append(new_radioactive)
                        print(f"\n[You acquired: {product_mol.name} ({product_mol.symbol})] ☢️ ")
                    else:
                        # Regular (stable) molecule
                        import copy
                        stable_copy = copy.deepcopy(product_mol)
                        new_inv.append(stable_copy)
                        print(f"\n[You acquired: {product_mol.name} ({product_mol.symbol})]")
                        
                        # Check for Thallium (the final stable product)
                        if product_mol.symbol == 'Tl':
                            print()
                            print("\n" + "─" * 50)
                            print("🎉 JUST FOR FUN")
                            print("─" * 50)
                            print("You decayed all the way to stable Thallium!")
                            self.player_ref.optional_molecules.add('Tl')
                
                replaced = True
            else:
                new_inv.append(item)
        
        self.player_ref.inventory = new_inv

        # Remove this timer from tracking
        if self.item_id in self.player_ref.decay_timers:
            del self.player_ref.decay_timers[self.item_id]
        
        self._is_decaying = False
        
        # Print a newline and prompt to show user they can continue
        print("\n➤ ", end='', flush=True)
    
    def decay(self):
        """Public method for forced decay (testing)"""
        with self.player_ref.inventory_lock:
            if self.item_id not in self.player_ref.decay_timers:
                return
            self._perform_decay()

    def cancel_timer(self):
        """Cancel the decay timer"""
        if self.timer:
            self.timer.cancel()

def find_molecule(user_input):
    if not user_input:
        return None

    # Step 1: Normalise subscript digits to ASCII
    subscript_map = str.maketrans('₀₁₂₃₄₅₆₇₈₉', '0123456789')
    normalised = user_input.strip().translate(subscript_map)

    # Step 2: Exact key match (fastest path, most common case)
    if normalised in MOLECULES:
        return normalised

    # Step 3: Case-insensitive key match
    normalised_lower = normalised.lower()
    for key in MOLECULES:
        if key.lower() == normalised_lower:
            return key

    # Step 4: Match against the molecule's display symbol (e.g. 'H₂O')
    for key, mol in MOLECULES.items():
        symbol_normalised = mol.symbol.translate(subscript_map)
        if symbol_normalised.lower() == normalised_lower:
            return key

    # Step 5: Match against the molecule's full name (e.g. 'water')
    for key, mol in MOLECULES.items():
        if mol.name.lower() == normalised_lower:
            return key

    return None

# Savegame feature (singular save possible)
def save_game(player):
    """Save the current game state to a file"""
    world_state = {}
    for loc_key in WORLD.keys():
        enemies_data = []
        for enemy in WORLD[loc_key].get('enemies', []):
            if isinstance(enemy, AntimatterEnemy):
                enemies_data.append({
                    'type': 'antimatter',
                    'particle_type': enemy.particle_type,
                    'symbol': enemy.symbol,
                    'defeated': enemy.defeated
                })
            elif isinstance(enemy, DarkMatterEnemy):
                enemies_data.append({
                    'type': 'darkmatter',
                    'name': enemy.name,
                    'max_hp': enemy.max_hp,
                    'current_hp': enemy.current_hp,
                    'defeated': enemy.defeated
                })
            elif isinstance(enemy, CrystalEnemy):
                enemies_data.append({
                    'type': 'crystal',
                    'name': enemy.name,
                    'lattice_strength': enemy.lattice_strength,
                    'current_strength': enemy.current_strength,
                    'defeated': enemy.defeated,
                    'vulnerable_to': enemy.vulnerable_to
                })
        world_state[loc_key] = {
            'items': WORLD[loc_key]['items'].copy(),
            'exits': WORLD[loc_key]['exits'].copy(),
            'hidden_exits': WORLD[loc_key]['hidden_exits'].copy(),
            'hidden_commands': WORLD[loc_key]['hidden_commands'].copy(),
            'apparatuses': WORLD[loc_key]['apparatuses'].copy(),
            'hidden': WORLD[loc_key].get('hidden', False),
            'enemies': enemies_data
        }
    
    # Save radioactive items with their remaining decay times
    radioactive_inventory = []
    for item in player.inventory:
        if hasattr(item, 'molecule'):  # It's a RadioactiveItem
            radioactive_inventory.append({
                'symbol': item.molecule.symbol,
                'remaining_time': item.get_remaining_time(),
                'molecule_key': None
            })
            # Find the actual key
            for key, mol in MOLECULES.items():
                if mol.symbol == item.molecule.symbol:
                    radioactive_inventory[-1]['molecule_key'] = key
                    break

    # Save current form if radioactive
    current_form_radioactive = None
    for item_id, radioactive_item in player.decay_timers.items():
        if radioactive_item.is_player_form:
            current_form_radioactive = radioactive_item.get_remaining_time()
            break

    # Save regular inventory (non-radioactive)
    regular_inventory = []
    for item in player.inventory:
        if not hasattr(item, 'molecule'):
            ###
            molecule_key = None
            for key, mol in MOLECULES.items():
                if mol.symbol == item.symbol:
                    molecule_key = key
                    break
            ###

            regular_inventory.append({
                ###
                'key': molecule_key,
                ###
                'symbol': item.symbol,
                'state': item.state
                })
    
    achievement_state = {key: data['unlocked'] for key, data in ACHIEVEMENTS.items()}

    save_data = {
        'current_form_key': [key for key, mol in MOLECULES.items() if mol.symbol == player.current_form.symbol][0],
        'current_state': player.current_form.state, 
        'inventory': regular_inventory,
        'current_form_radioactive_time': current_form_radioactive,
        'radioactive_inventory': radioactive_inventory,
        'collected_molecules': list(player.collected_molecules),
        'optional_molecules': list(player.optional_molecules),
        'location': player.location,
        'energy': player.energy,
        'silicon_atoms': player.silicon_atoms,
        'world_state': world_state,
        'discovered_commands': list(player.discovered_commands),
        'visited_locations': list(player.visited_locations),
        'rooms_cleared': list(player.rooms_cleared),
        'min_damage': player.min_damage,
        'max_damage': player.max_damage,
        'achievements': achievement_state
    }

    try:
        with open('molecular_odyssey_save.json', 'w') as f:
            json.dump(save_data, f, indent=2)
        print("\n💾 Game saved successfully!")
    except Exception as e:
        print(f"\n❌ Error saving game: {e}")

def load_game():
    """Load a saved game state"""
    try:
        with open('molecular_odyssey_save.json', 'r') as f:
            save_data = json.load(f)

        player = Player()

        # Restore current form
        form_key = save_data['current_form_key']
        import copy
        player.current_form = copy.deepcopy(MOLECULES[form_key])
        player.current_form.state = save_data['current_state']  

        # Restore regular inventory
        import copy
        player.inventory = []
        if 'inventory' in save_data:
            for item_data in save_data['inventory']:
                # Handle old format (just string) or new format (dict with symbol and state)
                if isinstance(item_data, str):
                    # Old save format - just symbol
                    symbol = item_data
                    state = None
                    ###
                    molecule_key = symbol
                    ###
                else:
                    # New save format - dict with symbol and state
                    ###
                    molecule_key = item_data.get('key', item_data.get('symbol'))
                    ###
                    symbol = item_data['symbol']
                    state = item_data.get('state')
                
                # Find the molecule by symbol
                found = False
                for mol_key, mol in MOLECULES.items():
                    if mol.symbol == symbol:
                        # Create a deep copy to avoid shared references
                        item_copy = copy.deepcopy(mol)
                        # Restore the saved state if available
                        if state:
                            item_copy.state = state
                        player.inventory.append(item_copy)
                        found = True
                        break
                if not found:
                    print(f"Warning: Could not find molecule with symbol '{symbol}'")

        # Restore radioactive inventory with timers
        if 'radioactive_inventory' in save_data:
            for radio_data in save_data['radioactive_inventory']:
                molecule_key = radio_data.get('molecule_key', radio_data.get('symbol'))
                remaining_time = radio_data['remaining_time']
                
                # Find the molecule
                found_mol = None
                for mol_key, mol in MOLECULES.items():
                    if mol_key == molecule_key or mol.symbol == radio_data.get('symbol'):
                        found_mol = mol
                        break
                
                if found_mol:
                    # Create radioactive item with remaining time
                    radioactive_item = RadioactiveItem(found_mol, player.next_item_id, player)
                    player.next_item_id += 1
                    if remaining_time > 0:
                        radioactive_item.start_decay_timer(remaining_time)
                        player.decay_timers[radioactive_item.item_id] = radioactive_item
                    player.inventory.append(radioactive_item)
                else:
                    print(f"Warning: Could not restore radioactive item '{molecule_key}'")

        # Restore current form as radioactive if needed
        if save_data.get('current_form_radioactive_time'):
            remaining_time = save_data['current_form_radioactive_time']
            if remaining_time > 0:
                radioactive_item = RadioactiveItem(player.current_form, player.next_item_id, player)
                player.next_item_id += 1
                radioactive_item.is_player_form = True
                radioactive_item.start_decay_timer(remaining_time)
                player.decay_timers[radioactive_item.item_id] = radioactive_item

        # Restore collected molecules
        player.collected_molecules = set(save_data['collected_molecules'])
        player.optional_molecules = set(save_data['optional_molecules'])

        # Restore location, energy, silicon atoms and world state
        player.location = save_data['location']
        player.energy = save_data['energy']
        player.silicon_atoms = save_data['silicon_atoms']
        player.min_damage = save_data['min_damage']
        player.max_damage = save_data['max_damage']

        if 'discovered_commands' in save_data:
            player.discovered_commands = set(save_data['discovered_commands'])

        if 'visited_locations' in save_data:
            player.visited_locations = set(save_data['visited_locations'])
        
        if 'rooms_cleared' in save_data:
            player.rooms_cleared = set(save_data['rooms_cleared'])

        if 'world_state' in save_data:
            for loc_key, loc_data in save_data['world_state'].items():
                if loc_key in WORLD:
                    if isinstance(loc_data, list):
                        WORLD[loc_key]['items'] = loc_data.copy()
                    else:
                        WORLD[loc_key]['items'] = loc_data['items'].copy()
                        WORLD[loc_key]['exits'] = loc_data['exits'].copy()
                        WORLD[loc_key]['hidden_exits'] = loc_data.get('hidden_exits', {}).copy()
                        WORLD[loc_key]['hidden_commands'] = loc_data['hidden_commands'].copy()
                        WORLD[loc_key]['apparatuses'] = loc_data['apparatuses'].copy()
                        WORLD[loc_key]['hidden'] = loc_data.get('hidden', False)

                        # Restore enemies if present
                        if 'enemies' in loc_data:
                            restored_enemies = []
                            for enemy_data in loc_data['enemies']:
                                if enemy_data['type'] == 'antimatter':
                                    enemy = AntimatterEnemy(
                                        enemy_data['particle_type'],
                                        enemy_data['symbol']
                                    )
                                    enemy.defeated = enemy_data['defeated']
                                    restored_enemies.append(enemy)
                                elif enemy_data['type'] == 'darkmatter':
                                    enemy = DarkMatterEnemy(
                                        enemy_data['name'],
                                        enemy_data['max_hp']
                                    )
                                    enemy.current_hp = enemy_data['current_hp']
                                    enemy.defeated = enemy_data['defeated']
                                    restored_enemies.append(enemy)
                                elif enemy_data['type'] == 'crystal':
                                    vulnerable = enemy_data.get('vulnerable_to')
                                    if vulnerable == 'acids':
                                        vulnerable = None
                                    enemy = CrystalEnemy(
                                        enemy_data['name'],
                                        enemy_data['lattice_strength'],
                                        vulnerable
                                    )
                                    enemy.current_strength = enemy_data['current_strength']
                                    enemy.defeated = enemy_data['defeated']
                                    restored_enemies.append(enemy)

                            WORLD[loc_key]['enemies'] = restored_enemies

        # Restore achievements
        if 'achievements' in save_data:
            for achievement_key, unlocked in save_data['achievements'].items():
                if achievement_key in ACHIEVEMENTS:
                    ACHIEVEMENTS[achievement_key]['unlocked'] = unlocked

        print(f"\n✅ Game loaded successfully!")
        return player

    except FileNotFoundError:
        print(f"\n❌ No save file found!")
        print(f"Type 'start', 'quit' or 'tutorial'")
        print()
        return None
    except Exception as e:
        print(f"\n❌ Error loading game: {e}")
        return None

# Define molecules and atoms
MOLECULES = {
    
    ##############
    # NON-METALS #
    ##############
    'Electron': Molecule('Electron', 'e⁻', 'plasma', 0,
                  'A single Electron. Highly reactive and lonely.',
                  ['highly reactive', 'elementary particle']),
    'Proton': Molecule('Proton', 'H⁺', 'plasma', 1,
                  'A single Proton. Highly reactive and lonely.',
                  ['highly reactive', 'elementary particle']),
    'Neutron': Molecule('Neutron', 'n', 'plasma', 1,
                  'A single Neutron. Non stable and lonely.',
                  ['elementary particle']),
    'Neutrino': Molecule('Neutrino', 'v', 'plasma', 0,
                  'A single Neutrino. only interacts very rarely with matter.',
                  ['elementary particle']),
    'StrangeMatter': Molecule('Strange Matter', 's', 'plasma', 1,
                  'Consists of strange particles. Does not decay by the same force as it was created.',
                  ['highly reactive', 'strangeness']),
    'Photon': Molecule('Photon', 'γ', 'plasma', 0,
                  'A single Photon. Highly energetic.',
                  ['highly energetic', 'luminescent']),
    'H': Molecule('Hydrogen Atom', 'H', 'gas', 1,
                  'A single hydrogen atom. Highly reactive and lonely.',
                  ['highly reactive', 'lightest element']),
    'He': Molecule('Helium Atom', 'He', 'gas', 4,
                   'Common helium isotope. Fusion product.',
                  ['stable', 'noble gas', 'fusion product', 'pink if electrically excited']), 
    'C': Molecule('Carbon Atom', 'C', 'solid', 12,
                  'The basis of organic chemistry. Forms four bonds.',
                  ['tetrahedral bonding', 'organic building block']),
    'N': Molecule('Nitrogen Atom', 'N', 'gas', 14,
                  'Essential for amino acids and DNA bases.',
                  ['triple bond capable']),
    'O': Molecule('Oxygen Atom', 'O', 'gas', 16,
                  'A single oxygen atom. Desperately wants to bond.',
                  ['reactive', 'oxidizer']),
    'F': Molecule('Fluorine Atom', 'F', 'gas', 19,
                  'A single fluorine atom. Extremely reactive and hungry for a bond.',
                  ['extremely reactive', 'oxidizer']),
    'Ne': Molecule('Neon Atom', 'Ne', 'gas', 20,
                   'Common noble gas.',
                  ['stable', 'noble gas', 'red if electrically excited']),
    'P': Molecule('Phosphorus Atom', 'P', 'solid', 31,
                  'Essential for DNA backbones and biological energy storage. Wants to bond',
                  ['highly reactive']),
    'S': Molecule('Sulfur Atom', 'S', 'solid', 32,
                  'A single sulfur atom. Important for amino acids.',
                  ['reactive', 'pungent']),
    'Cl': Molecule('Chlorine Atom', 'Cl', 'gas', 35,
                  'A single chlorine atom. Highly reactive. Wants a bond.',
                  ['highly reactive', 'oxidizer']),
    'Ar': Molecule('Argon Atom', 'Ar', 'gas', 40,
                   'Most common noble gas. Inertizer',
                  ['stable', 'noble gas', 'purple if electrically excited']),
    'Br': Molecule('Bromine Atom', 'Br', 'liquid', 80,
                  'A single bromine atom. Highly reactive. Wants a bond.',
                  ['highly reactive', 'oxidizer']),
    'Kr': Molecule('Krypton Atom', 'Kr', 'gas', 84,
                   'Noble gas. Inertizer',
                  ['stable', 'noble gas', 'blue if electrically excited']),
    'I': Molecule('Iodine Atom', 'I', 'solid', 127,
                  'A single iodine atom. highly reactive.',
                  ['highly reactive', 'oxidizer']),
    'Xe': Molecule('Xenon Atom', 'Xe', 'gas', 131,
                   'Noble gas. Able to react to highly electron negative substances.',
                  ['stable', 'noble gas', 'faintly purple if electrically excited']),

    
    #############
    # MOLECULES #
    #############
    'H2': Molecule('Hydrogen Gas', 'H₂', 'gas', 2,
                   'A diatomic molecule. Light, flammable, and eager to react.',
                   ['flammable', 'very light', 'diatomic']),
    'D2': Molecule('Deuterium Gas', 'D₂', 'gas', 4,
                   'A diatomic molecule. Light, flammable, and eager to react.',
                   ['flammable', 'very light', 'diatomic']),
    'O2': Molecule('Oxygen Gas', 'O₂', 'gas', 32,
                   'Diatomic oxygen. Essential for combustion and respiration.',
                   ['oxidizer', 'diatomic', 'supports combustion']),
    'O3' : Molecule('Ozone', 'O₃', 'gas', 48,
                   'Triatomic oxygen. Formed in the stratosphere by effect of UV-C radiation.',
                   ['oxidizer', 'highly reactive']),
    'H2O': Molecule('Water', 'H₂O', 'liquid', 18,
                    'The universal solvent. Liquid at room temperature.',
                    ['polar', 'solvent', 'can freeze', 'can evaporate']),
    'D2O': Molecule('Heavy Water', 'D₂O', 'liquid', 20,
                    'Water with H-2 isotope. How could one get access to that?',
                    ['polar', 'solvent', 'can freeze', 'can evaporate']),
    'H2O2': Molecule('Hydrogen Peroxide', 'H₂O₂', 'liquid', 34,
                    'Strong oxidizer. Liquid at room temperature.',
                    ['polar', 'oxidizer']),
    'N2': Molecule('Nitrogen Gas', 'N₂', 'gas', 28,
                   'Inert diatomic nitrogen. Very stable triple bond.',
                   ['inert', 'stable']),
    'F2': Molecule('Fluorine Gas', 'F₂', 'gas', 38,
                   'Diatomic fluorine. Low dissociation energy -> extreme reactivity.',
                   ['Most reactive molecule', 'highly toxic', 'halogen', 'oxidizer']),
    'P4': Molecule('Phosphorus', 'P₄', 'solid', 124,
                  'Natural form of phosphorus.',
                  ['reactive', 'toxic']),
    'S8': Molecule('Sulfur', 'S₈', 'solid', 256,
                  'Most common natural form of sulfur.',
                  ['reactive']),
    'Cl2': Molecule('Chlorine', 'Cl₂', 'gas', 70,
                   'Diatomic Chlorine. Very reactive',
                   ['highly reactive', 'highly toxic', 'halogen', 'oxidizer']),
    'Br2': Molecule('Bromine', 'Br₂', 'liquid', 70,
                   'Diatomic Bromine. Very reactive',
                   ['highly reactive', 'highly toxic','can evaporate', 'stinking', 'halogen']),
    'I2': Molecule('Iodine', 'I₂', 'solid', 254,
                   'Diatomic Iodine. Very reactive. Solid at room temperature',
                   ['reactive', 'can sublimate', 'halogen', 'toxic', 'oxidizer']),
    'CO': Molecule('Carbon Monoxide', 'CO', 'gas', 28,
                    'Odorless, flammable gas. Forms a stable triple bond.',
                    ['toxic', 'flammable']),
    'CO2': Molecule('Carbon Dioxide', 'CO₂', 'gas', 44,
                    'Produced by respiration. Can be solid (dry ice) at low temp.',
                    ['acidic', 'weak acid', 'photosynthesis substrate']),
    'NH3': Molecule('Ammonia', 'NH₃', 'gas', 17,
                    'Pungent gas. Important for nitrogen metabolism.',
                    ['basic', 'pungent', 'soluble']),
    'HBr': Molecule('Hydrogen Bromide', 'HBr', 'gas', 81,
                    'Toxic gas. Can be solvated in water, forming a strong acid',
                    ['acidic', 'strong acid', 'Halohydrogen', 'toxic']),
    'HF': Molecule('Hydrogen Fluoride', 'HF', 'gas', 20,
                    'Toxic gas. Can be solvated in water, forming a weak acid',
                    ['acidic', 'weak acid', 'Halohydrogen', 'highly toxic', 'highly reactive']),
    'HCl': Molecule('Hydrogen Chloride', 'HCl', 'gas', 36,
                    'Toxic gas. Can be solvated in water, forming a strong acid',
                    ['acidic', 'strong acid', 'Halohydrogen', 'toxic']),
    'HI': Molecule('Hydrogen Iodide', 'HI', 'gas', 128,
                    'Toxic gas. Can be solvated in water, forming a strong acid',
                    ['acidic', 'strong acid', 'Halohydrogen', 'toxic']),
    'H2SO4': Molecule('Sulfuric acid', 'H₂SO₄', 'liquid', 98,
                    'Strong acid.',
                    ['acidic', 'strong acid', 'oxidizer']),
    'HNO3': Molecule('Nitric acid', 'HNO₃', 'liquid', 63,
                    'Strong acid',
                    ['acidic', 'strong acid', 'oxidizer']),
    'H3PO4': Molecule('Phosphoric acid', 'H₃PO₄', 'solid', 98,
                    'Medium strong acid.',
                    ['acidic', 'acid']),
    'COCl2': Molecule('Phosgene', 'COCl₂', 'gas', 99,
                    'Phosgene, a potent reactant but also an evenly potent toxine.',
                    ['chemical weapon', 'extremely toxic']),
    'KrF2': Molecule('Kryptondifluoride', 'KrF₂', 'solid', 122,
                    'First synthesized Krypton compound.',
                    ['metastable', 'noble gas compound']),
    'Aqua-Regia': Molecule('Aqua-Regia', 'Aqua Regia', 'liquid', 'N/A',
                    'Super acid',
                    ['acidic', 'superacid', 'oxidizer']),
    
    # Minerals
    'MgO': Molecule('Magnesia', 'MgO', 'solid', 40,
                    'White powder.',
                    ['insoluble']),
    'CaCO3': Molecule('Calciumcarbonate', 'CaCO₃', 'solid', 100,
                     'White powder.',
                     ['insoluble']),
    'NaCl': Molecule('Sodium Chloride', 'NaCl', 'solid', 58,
                    'Table Salt. Important electrolyte.',
                    ['soluble']),
    'NaBr': Molecule('Sodium Bromide', 'NaBr', 'solid', 103,
                    'White powder.',
                    ['soluble']),
    'KBr': Molecule('Potassium Bromide', 'KBr', 'solid', 119,
                    'White salt. Used for medicinal purposes and in spectroscopy.',
                    ['soluble']),
    'CaF2': Molecule('Calcium Fluoride', 'CaF₂', 'solid', 78,
                    'White powder.',
                    ['insoluble']),
    'CaSO4': Molecule('Calcium Sulfate', 'CaSO₄', 'solid', 136,
                    'White powder. Often contains crystal water.',
                    ['insoluble']),
    'Na2SO4': Molecule('Sodium Sulfate', 'Na₂SO₄', 'solid', 142,
                    'White powder. Often contains crystal water.',
                    ['soluble']),
    'Na2CO3': Molecule('Sodium Carbonate', 'Na₂CO₃', 'solid', 106,
                    'White powder. Often contains crystal water.',
                    ['soluble', 'basic']),
    'Na2HPO4': Molecule('Disodium Phosphate', 'Na₂HPO₄', 'solid', 142,
                    'White crystals. Used in buffer solutions.',
                    ['soluble', 'hygroscopic']),
    'K2SO4': Molecule('Potassium Sulfate', 'K₂SO₄', 'solid', 174,
                    'White powder.',
                    ['soluble']),
    'FeSO4': Molecule('Iron(II) Sulfate', 'FeSO₄', 'solid', 152,
                    'White powder.',
                    ['soluble']),
    'CrCl3': Molecule('Chromium(III) Chloride', 'CrCl₃', 'solid', 158,
                    'Purple Solid.',
                    ['soluble']),
    'CrCl2': Molecule('Chromium(II) Chloride', 'CrCl₂', 'solid', 123,
                    'Solid.',
                    ['soluble', 'hygroscopic']),

    ###########
    # ORGANIC #
    ###########
    
    # Alkanes
    'CH4': Molecule('Methane', 'CH₄', 'gas', 16,
                    'Simplest hydrocarbon. Natural gas.',
                    ['flammable', 'hydrocarbon', 'alkane']),
    'Ethane': Molecule('Ethane', 'C₂H₆', 'gas', 30,
                 'Two-carbon alkane. Component of natural gas.',
                 ['flammable', 'hydrocarbon', 'alkane']),
    'Propane': Molecule('Propane', 'C₃H₈', 'gas', 44,
                 'Three-carbon alkane. Used as fuel.',
                 ['flammable', 'hydrocarbon', 'alkane']),
    'Butane': Molecule('Butane', 'C₄H₁₀', 'gas', 58,
                  'Four-carbon alkane. Lighter fluid.',
                  ['flammable', 'hydrocarbon', 'alkane']),
    'Pentane': Molecule('Pentane', 'C₅H₁₂', 'liquid', 72,
                  'Five-carbon alkane. Liquid at room temperature.',
                  ['flammable', 'hydrocarbon', 'alkane', 'volatile']),
    'Hexane': Molecule('Hexane', 'C₆H₁₄', 'liquid', 86,
                  'Six-carbon alkane. Common laboratory solvent.',
                  ['flammable', 'hydrocarbon', 'alkane', 'solvent']),
    'Heptane': Molecule('Heptane', 'C₇H₁₆', 'liquid', 100,
                  'Seven-carbon alkane. Gasoline component.',
                  ['flammable', 'hydrocarbon', 'alkane']),
    'Octane': Molecule('Octane', 'C₈H₁₈', 'liquid', 114,
                  'Eight-carbon alkane. Primary gasoline component.',
                  ['flammable', 'hydrocarbon', 'alkane', 'fuel']),
    'Nonane': Molecule('Nonane', 'C₉H₂₀', 'liquid', 128,
                  'Nine-carbon alkane. Jet fuel component.',
                  ['flammable', 'hydrocarbon', 'alkane']),
    'Decane': Molecule('Decane', 'C₁₀H₂₂', 'liquid', 142,
                   'Ten-carbon alkane. Diesel fuel component.',
                   ['flammable', 'hydrocarbon', 'alkane']),
    'Undecane': Molecule('Undecane', 'C₁₁H₂₄', 'liquid', 156,
                   'Eleven-carbon alkane. Diesel fuel component.',
                   ['flammable', 'hydrocarbon', 'alkane']),
    'Dodecane': Molecule('Dodecane', 'C₁₂H₂₆', 'liquid', 170,
                   'Twelve-carbon alkane. Kerosene component.',
                   ['flammable', 'hydrocarbon', 'alkane']),
    'Tridecane': Molecule('Tridecane', 'C₁₃H₂₈', 'liquid', 184,
                   'Thirteen-carbon alkane. Diesel fuel component.',
                   ['flammable', 'hydrocarbon', 'alkane']),
    'Tetradecane': Molecule('Tetradecane', 'C₁₄H₃₀', 'liquid', 198,
                   'Fourteen-carbon alkane. Diesel fuel component.',
                   ['flammable', 'hydrocarbon', 'alkane']),
    'Pentadecane': Molecule('Pentadecane', 'C₁₅H₃₂', 'liquid', 212,
                   'Fifteen-carbon alkane. Heavy diesel component.',
                   ['flammable', 'hydrocarbon', 'alkane']),
    'Hexadecane': Molecule('Hexadecane', 'C₁₆H₃₄', 'liquid', 226,
                   'Sixteen-carbon alkane. Cetane standard for diesel.',
                   ['flammable', 'hydrocarbon', 'alkane']),
    'Heptadecane': Molecule('Heptadecane', 'C₁₇H₃₆', 'solid', 240,
                   'Seventeen-carbon alkane. Waxy solid at room temperature.',
                   ['flammable', 'hydrocarbon', 'alkane', 'waxy']),
    'Octadecane': Molecule('Octadecane', 'C₁₈H₃₈', 'solid', 254,
                   'Eighteen-carbon alkane. Waxy solid. Component of paraffine.',
                   ['flammable', 'hydrocarbon', 'alkane', 'waxy']),

    # Halogenalkanes
    'Bromomethane': Molecule('Bromomethane', 'CH₃Br', 'gas', 95,
                    'Bromated Methane.',
                    ['toxic', 'halogenalkane']),
    'Bromoethane': Molecule('Bromoethane', 'C₂H₅Br', 'gas', 109,
                    'Bromated Ethane.',
                    ['flammable', 'halogenalkane']),
    'Bromopropane': Molecule('Bromopropane', '1-Bromopropane', 'liquid', 123,
                    'Bromated Propane.',
                    ['flammable', 'halogenalkane']),
    'Bromobutane': Molecule('Bromobutane', '1-Bromobutane', 'liquid', 137,
                    'Bromated Butane.',
                    ['flammable', 'halogenalkane']),
    'Bromopentane': Molecule('Bromopentane', '1-Bromopentane', 'liquid', 151,
                    'Bromated Pentane.',
                    ['flammable', 'halogenalkane']),
    'Bromohexane': Molecule('Bromohexane', '1-Bromohexane', 'liquid', 165,
                    'Bromated Hexane.',
                    ['flammable', 'halogenalkane']),
    'Bromohaptane': Molecule('Bromoheptane', '1-Bromoheptane', 'liquid', 179,
                    'Bromated Heptane.',
                    ['flammable', 'halogenalkane']),
    'Bromooctane': Molecule('Bromooctane', '1-Bromooctane', 'liquid', 193,
                    'Bromated Octane.',
                    ['halogenalkane']),
    'Bromononane': Molecule('Bromononane', '1-Bromononane', 'liquid', 207,
                    'Bromated Nonane.',
                    ['halogenalkane']),
    'Bromodecane': Molecule('Bromodecane', '1-Bromodecane', 'liquid', 221,
                    'Bromated Decane.',
                    ['halogenalkane']),

    # Alcohols
    'Methanol': Molecule('Methanol', 'CH₃OH', 'liquid', 32,
                  'Wood alcohol. Toxic to humans.',
                  ['alcohol', 'toxic', 'polar']),
    'Ethanol': Molecule('Ethanol', 'C₂H₅OH', 'liquid', 46,
                   'Drinking alcohol. Produced by fermentation.',
                   ['alcohol', 'solvent', 'polar']),
    'Butanol': Molecule('Butanol', '1-Butanol', 'liquid', 74,
                  'Naturally occurring alcohol.',
                  ['alcohol', 'flammable', 'polar']),
    'Octanol': Molecule('Octanol', '1-Octanol', 'liquid', 130,
                   'Naturally occurring alcohol.',
                   ['alcohol', 'flammable', 'polar']),
    'Glycerol': Molecule('Glycerol', 'C₃H₈O₃', 'liquid', 92,
                  'Three-carbon alcohol. Backbone of lipids.',
                  ['alcohol', 'viscous', 'polar']), 

    # Carboxylic Acids
    'Formic-Acid': Molecule('Formic Acid', 'CH₂O₂', 'liquid', 46,
                  'Found in ant venom. Simplest carboxylic acid.',
                  ['acidic', 'weak acid', 'corrosive']),
    'Acetic-Acid': Molecule('Acetic Acid', 'C₂H₄O₂', 'liquid', 60,
                   'Vinegar. Produced by fermentation.',
                   ['acidic', 'weak acid', 'sour']),

    # Others 
    'Formaldehyde': Molecule('Formaldehyde', 'CH₂O', 'gas', 30,
                    'Simplest aldehyde.',
                    ['flammable', 'aldehyde']),
    'Ethyleneoxide': Molecule('Ethyleneoxide', 'C₂H₄O', 'gas', 44,
                    'Highly explosive and highly toxic.',
                    ['flammable', 'toxic']),
    'Ethyleneglycol': Molecule('Ethyleneglycol', 'Ethyleneglycol', 'liquid', 62,
                    'simplest dialcohol. Tastes sweet',
                    ['slightly toxic', 'alcohol']),
    '2-Hydroxyethanal': Molecule('2-Hydroxyethanal', '2-Hydroxyethanal', 'liquid', 44,
                    'Metabolite of Ethyleneglycol.',
                    ['aldehyde']),

    # Sugars
    'Glucose': Molecule('Glucose', 'C₆H₁₂O₆', 'solid', 180,
                        'Blood sugar. Energy currency of cells.',
                        ['sweet', 'energy source', 'soluble']),
    'Ribose': Molecule('Ribose', 'Ribose', 'solid', 150,
                    'Five-carbon sugar. Component of RNA.',
                    ['sugar', 'pentose', 'nucleotide component']),
    'Deoxyribose': Molecule('Deoxyribose', 'Deoxyribose', 'solid', 134,
                    'Five-carbon sugar. Component of DNA.',
                    ['sugar', 'pentose', 'nucleotide component']),
    
    # Metalloorganyls
    'Chromiumacetate': Molecule('Chromium(II) Acetate', 'Chromiumacetate', 'solid', 376,
                        'A red solid in its hydrated form. Has a rare 4 fold Cr-Cr bond.',
                        ['4-fold bond', 'insoluble']),
    'Sodiumacetate': Molecule('Sodium Acetate', 'Sodiumacetate', 'solid', 82,
                        'A salt of acetic acid. Used for buffer solutions.',
                        ['soluble']),

    # Porphyrins and Pigments
    'Heme': Molecule('Heme', 'Heme', 'solid', 616,
                    'Iron-containing prosthetic group. Oxygen carrier in hemoglobin.',
                    ['porphyrin', 'iron complex', 'oxygen binding', 'red pigment']),
    'Chlorophyll-a': Molecule('Chlorophyll-a', 'Chlorophyll-a', 'solid', 893,
                            'Primary photosynthetic pigment.',
                            ['porphyrin', 'photosynthetic', 'green pigment']),
    
    # Energy molecules
    'Adenosine': Molecule('Adenosine', 'Adenosine', 'solid', 267,
                      'Adenine nucleoside. Precursor to ATP.',
                      ['nucleoside', 'precursor']),
    'ATP': Molecule('Adenosine Triphosphate', 'ATP', 'solid', 507,
                    'Cellular energy currency. Three phosphate groups.',
                    ['energy carrier', 'nucleotide', 'phosphorylated']),
    'ADP': Molecule('Adenosine Diphosphate', 'ADP', 'solid', 427,
                    'ATP after energy release. Two phosphate groups.',
                    ['energy carrier', 'nucleotide', 'phosphorylated']),
    'AMP': Molecule('Adenosine Monophosphate', 'AMP', 'solid', 347,
                    'Single phosphate nucleotide.',
                    ['nucleotide', 'phosphorylated']),
    
    # Nitrogen compounds
    'Urea': Molecule('Urea', 'Urea', 'solid', 60,
                    'Main nitrogen waste product in mammals.',
                    ['waste product', 'nitrogen metabolism', 'soluble']),
    
    # DNA/RNA bases
    'Guanine': Molecule('Guanine', 'Guanine', 'solid', 151,
                    'DNA/RNA base. Pairs with cytosine.',
                    ['nucleobase', 'purine', 'aromatic']),
    'Cytosine': Molecule('Cytosine', 'Cytosine', 'solid', 111,
                     'DNA/RNA base. Pairs with guanine.',
                     ['nucleobase', 'pyrimidine', 'aromatic']),
    'Thymine': Molecule('Thymine', 'Thymine', 'solid', 126,
                    'DNA base. Pairs with adenine.',
                    ['nucleobase', 'pyrimidine', 'aromatic', 'DNA only']),
    'Uracil': Molecule('Uracil', 'Uracil', 'solid', 112,
                   'RNA base. Replaces thymine. Pairs with adenine.',
                   ['nucleobase', 'pyrimidine', 'aromatic', 'RNA only']),
    'Adenine': Molecule('Adenine', 'Adenine', 'solid', 135,
                        'DNA/RNA base. Pairs with thymine/uracil.',
                        ['nucleobase', 'purine']),
    
    # Amino Acids
    # Aliphatic (nonpolar)
    'Glycine': Molecule('Glycine', 'Glycine', 'solid', 75,
                    'Simplest amino acid. Only achiral amino acid.',
                    ['amino acid', 'aliphatic', 'nonpolar', 'Gly', 'G']),
    'Alanine': Molecule('Alanine', 'Alanine', 'solid', 89,
                    'Small amino acid with methyl side chain.',
                    ['amino acid', 'aliphatic', 'nonpolar', 'Ala', 'A']),
    'Valine': Molecule('Valine', 'Valine', 'solid', 117,
                   'Branched-chain amino acid. Essential.',
                   ['amino acid', 'aliphatic', 'nonpolar', 'branched', 'Val', 'V']),
    'Leucine': Molecule('Leucine', 'Leucine', 'solid', 131,
                    'Branched-chain amino acid. Essential.',
                    ['amino acid', 'aliphatic', 'nonpolar', 'branched', 'Leu', 'L']),
    'Isoleucine': Molecule('Isoleucine', 'Isoleucine', 'solid', 131,
                       'Branched-chain amino acid. Essential. Isomer of leucine.',
                       ['amino acid', 'aliphatic', 'nonpolar', 'branched', 'Ile', 'I']),
    'Proline': Molecule('Proline', 'Proline', 'solid', 115,
                    'Cyclic amino acid. Creates kinks in proteins.',
                    ['amino acid', 'cyclic', 'nonpolar', 'Pro', 'P']),

    # Aromatic
    'Phenylalanine': Molecule('Phenylalanine', 'Phenylalanine', 'solid', 165,
                          'Aromatic amino acid with benzene ring. Essential.',
                          ['amino acid', 'aromatic', 'nonpolar', 'Phe', 'F']),
    'Tyrosine': Molecule('Tyrosine', 'Tyrosine', 'solid', 181,
                     'Aromatic amino acid with hydroxyl group.',
                     ['amino acid', 'aromatic', 'polar', 'Tyr', 'Y']),
    'Tryptophan': Molecule('Tryptophan', 'Tryptophan', 'solid', 204,
                       'Largest amino acid. Contains indole ring. Essential.',
                       ['amino acid', 'aromatic', 'nonpolar', 'Trp', 'W']),

    # Sulfur-containing
    'Cysteine': Molecule('Cysteine', 'Cysteine', 'solid', 121,
                     'Contains thiol group. Forms disulfide bonds.',
                     ['amino acid', 'sulfur-containing', 'polar', 'Cys', 'C']),
    'Methionine': Molecule('Methionine', 'Methionine', 'solid', 149,
                       'Contains thioether group. Start codon. Essential.',
                       ['amino acid', 'sulfur-containing', 'nonpolar', 'Met', 'M']),

    # Hydroxyl-containing (polar, uncharged)
    'Serine': Molecule('Serine', 'Serine', 'solid', 105,
                   'Small polar amino acid with hydroxyl group.',
                   ['amino acid', 'hydroxyl', 'polar', 'Ser', 'S']),
    'Threonine': Molecule('Threonine', 'Threonine', 'solid', 119,
                      'Polar amino acid with hydroxyl group. Essential.',
                      ['amino acid', 'hydroxyl', 'polar', 'Thr', 'T']),

    # Amide-containing (polar, uncharged)
    'Asparagine': Molecule('Asparagine', 'Asparagine', 'solid', 132,
                       'Polar amino acid with amide side chain.',
                       ['amino acid', 'amide', 'polar', 'Asn', 'N']),
    'Glutamine': Molecule('Glutamine', 'Glutamine', 'solid', 146,
                      'Polar amino acid with amide side chain.',
                      ['amino acid', 'amide', 'polar', 'Gln', 'Q']),

    # Acidic (negatively charged)
    'Aspartate': Molecule('Aspartic Acid', 'Aspartate', 'solid', 133,
                      'Acidic amino acid. Negatively charged at pH 7.',
                      ['amino acid', 'acidic', 'charged', 'Asp', 'D']),
    'Glutamate': Molecule('Glutamic Acid', 'Glutamate', 'solid', 147,
                      'Acidic amino acid. Neurotransmitter.',
                      ['amino acid', 'acidic', 'charged', 'Glu', 'E']),

    # Basic (positively charged)
    'Lysine': Molecule('Lysine', 'Lysine', 'solid', 146,
                   'Basic amino acid. Positively charged at pH 7. Essential.',
                   ['amino acid', 'basic', 'charged', 'Lys', 'K']),
    'Arginine': Molecule('Arginine', 'Arginine', 'solid', 174,
                     'Basic amino acid. Most positively charged.',
                     ['amino acid', 'basic', 'charged', 'Arg', 'R']),
    'Histidine': Molecule('Histidine', 'Histidine', 'solid', 155,
                      'Basic amino acid. Can be charged or uncharged. Essential.',
                      ['amino acid', 'basic', 'aromatic', 'His', 'H']),

    # Lipid Components
    'POPC': Molecule('Phosphatidylcholine', 'POPC', 'liquid', 734,
                                'Major component of cell membranes.',
                                ['phospholipid', 'membrane component', 'amphipathic']),
    'Cholesterol': Molecule('Cholesterol', 'Cholesterol', 'solid', 387,
                        'Steroid lipid. Membrane component.',
                        ['steroid', 'lipid', 'membrane component']),

    ##########
    # METALS #
    ##########
    'Li': Molecule('Lithium', 'Li', 'solid', 7,
                   'Alkali metal. reactive.',
                   ['metal', 'reactive']),
    'Be': Molecule('Beryllium', 'Be', 'solid', 9,
                   'Metallic element. highly toxic.',
                   ['metal', 'toxic']),
    'B': Molecule('Boron', 'B', 'solid', 11,
                   'Metalloid element. Tends to form electron-poor bonds',
                   ['fusible', 'metalloid', 'hard', 'reducer']),
    'Na': Molecule('Sodium', 'Na', 'solid', 23,
                   'Alkali metal. Highly reactive. Important electrolyte',
                   ['metal', 'highly reactive']),
    'Mg': Molecule('Magnesium', 'Mg', 'solid', 24,
                   'Metallic element. Burns extremely hot. Important electrolyte.',
                   ['metal']),
    'Al': Molecule('Aluminum', 'Al', 'solid', 27,
                   'Metallic element. Very important material',
                   ['metal', 'conductive']),
    'K': Molecule('Potassium', 'K', 'solid', 39,
                   'Alkali metal. Highly reactive. Important electrolyte',
                   ['metal', 'highly reactive']),
    'Ca': Molecule('Calcium', 'Ca', 'solid', 40,
                   'Metallic element. Necessary for building skeletons.',
                   ['metal', 'conductive']),
    'Sc': Molecule('Scandium', 'Sc', 'solid', 45,
                   'Metallic element.',
                   ['metal', 'light metal']),
    'Ti': Molecule('Titanium', 'Ti', 'solid', 48,
                   'Metallic element. Very strong. Used for surgical applications',
                   ['metal']),
    'V': Molecule('Vanadium', 'V', 'solid', 51,
                   'Metallic element. Used in steel production',
                   ['metal']),
    'Cr': Molecule('Chromium', 'Cr', 'solid', 52,
                   'Metallic element. Strong and shiny.',
                   ['metal']),
    'Mn': Molecule('Manganese', 'Mn', 'solid', 55,
                   'Metallic element. Used in batteries.',
                   ['metal']),
    'Fe': Molecule('Iron', 'Fe', 'solid', 56,
                   'Metallic element. Strong and magnetic.',
                   ['metal', 'magnetic', 'ductile']),
    'Co': Molecule('Cobalt', 'Co', 'solid', 59,
                   'Metallic element. Strong and magnetic.',
                   ['metal', 'magnetic']),
    'Ni': Molecule('Nickel', 'Ni', 'solid', 59,
                   'Metallic element. Strong and magnetic.',
                   ['metal', 'magnetic', 'allergen']),
    'Cu': Molecule('Copper', 'Cu', 'solid', 64,
                   'Metallic element. Excellent conductor.',
                   ['metal', 'conductive', 'ductile']),
    'Zn': Molecule('Zinc', 'Zn', 'solid', 65,
                   'Metallic element. Important electrolyte.',
                   ['metal', 'brittle']),
    'Ga': Molecule('Gallium', 'Ga', 'solid', 70,
                   'Metallic element. Very low melting point.',
                   ['metal']),
    'Ge': Molecule('Germanium', 'Ge', 'solid', 73,
                   'Metalloid element. One of few substances with density anomaly',
                   ['metalloid', 'semiconductor']),
    'As': Molecule('Arsenic', 'As', 'solid', 75,
                   'Metalloid element. Popular among murderers',
                   ['metalloid', 'highly toxic']),
    'Se': Molecule('Selenium', 'Se', 'solid', 79,
                   'Metalloid element.',
                   ['metalloid', 'semiconductor']),
    'Rb': Molecule('Rubidium', 'Rb', 'solid', 85,
                   'Alkali metal. Extremely reactive.',
                   ['metal', 'extremely reactive']),
    'Sr': Molecule('Strontium', 'Sr', 'solid', 88,
                   'Metallic element. Very similar to Calcium but not essential.',
                   ['metal', 'reactive']),
    'Y': Molecule('Yttrium', 'Y', 'solid', 89,
                   'Metallic element. Rare earth element. Used in many alloys.',
                   ['metal']),
    'Zr': Molecule('Zirconium', 'Zr', 'solid', 91,
                   'Metallic element. Non toxic',
                   ['metal', 'ductile', 'heavy metal']),
    'Nb': Molecule('Niobium', 'Nb', 'solid', 93,
                   'Metallic element. Very similar to Tantalum.',
                   ['metal']),
    'Mo': Molecule('Molybdenum', 'Mo', 'solid', 96,
                   'Metallic element. Used in steel production.',
                   ['metal']),
    'Ru': Molecule('Ruthenium', 'Ru', 'solid', 101,
                   'Metallic element.',
                   ['metal', 'conductive', 'very rare']),
    'Rh': Molecule('Rhodium', 'Rh', 'solid', 103,
                   'Metallic element. Precious metal. Catalytic activity.',
                   ['metal']),
    'Pd': Molecule('Palladium', 'Pd', 'solid', 106,
                   'Metallic element. Precious metal. Catalytic activity.',
                   ['metal']),
    'Ag': Molecule('Silver', 'Ag', 'solid', 108,
                   'Metallic element. Precious metal. Disinfectant.',
                   ['metal']),
    'Cd': Molecule('Cadmium', 'Cd', 'solid', 112,
                   'Metallic element.',
                   ['metal', 'highly toxic', 'ductile']),
    'In': Molecule('Indium', 'In', 'solid', 115,
                   'Metallic element.',
                   ['metal', 'heavy metal', 'ductile']),
    'Sn': Molecule('Tin', 'Sn', 'solid', 119,
                   'Metallic element. Low melting point.',
                   ['metal', 'ductile', 'heavy metal']),
    'Sb': Molecule('Antimony', 'Sb', 'solid', 122,
                   'Metalloid element.',
                   ['metalloid', 'toxic']),
    'Te': Molecule('Tellurium', 'Te', 'solid', 128,
                   'Metalloid element.',
                   ['metalloid', 'semiconductor', 'toxic']),
    'Cs': Molecule('Cesium', 'Cs', 'solid', 133,
                   'Alkali metal. Extremely reactive. Very low melting point',
                   ['metal', 'extremely reactive']),
    'Ba': Molecule('Barium', 'Ba', 'solid', 137,
                   'Metallic element. Has to be stored in protective liquid.',
                   ['metal', 'highly reactive']),
    'La': Molecule('Lanthanum', 'La', 'solid', 139,
                   'Metallic element. Used in electrical industry.',
                   ['metal', 'lanthanoid']),
    'Ce': Molecule('Cerium', 'Ce', 'solid', 140,
                   'Metallic element. Used in electrical industry.',
                   ['metal', 'lanthanoid']),
    'Pr': Molecule('Praseodymium', 'Pr', 'solid', 141,
                   'Metallic element. Used in electrical industry.',
                   ['metal', 'lanthanoid']),
    'Nd': Molecule('Neodymium', 'Nd', 'solid', 144,
                   'Metallic element. Used for supermagnets.',
                   ['metal', 'lanthanoid']),
    'Pm': Molecule('Promethium', 'Pm', 'solid', 147,
                   'Metallic element. Used in electrical industry.',
                   ['metal', 'lanthanoid']),
    'Sm': Molecule('Samarium', 'Sm', 'solid', 150,
                   'Metallic element. Used in electrical industry.',
                   ['metal', 'lanthanoid']),
    'Eu': Molecule('Europium', 'Eu', 'solid', 152,
                   'Metallic element. Used in electrical industry.',
                   ['metal', 'lanthanoid']),
    'Gd': Molecule('Gadolinium', 'Gd', 'solid', 157,
                   'Metallic element. Used in electrical industry.',
                   ['metal', 'lanthanoid']),
    'Tb': Molecule('Terbium', 'Tb', 'solid', 159,
                   'Metallic element. Used in electrical industry.',
                   ['metal', 'lanthanoid']),
    'Dy': Molecule('Dysprosium', 'Dy', 'solid', 163,
                   'Metallic element. Used in electrical industry.',
                   ['metal', 'lanthanoid']),
    'Ho': Molecule('Holmium', 'Ho', 'solid', 165,
                   'Metallic element. Used in electrical industry.',
                   ['metal', 'lanthanoid']),
    'Er': Molecule('Erbium', 'Er', 'solid', 167,
                   'Metallic element. Used in electrical industry.',
                   ['metal', 'lanthanoid']),
    'Tm': Molecule('Thulium', 'Tm', 'solid', 169,
                   'Metallic element. Used in electrical industry.',
                   ['metal', 'lanthanoid']),
    'Yb': Molecule('Ytterbium', 'Yb', 'solid', 173,
                   'Metallic element. Used in electrical industry.',
                   ['metal', 'lanthanoid']),
    'Lu': Molecule('Lutetium', 'Lu', 'solid', 175,
                   'Metallic element. Used in electrical industry.',
                   ['metal', 'lanthanoid']),
    'Hf': Molecule('Hafnium', 'Hf', 'solid', 178, 
                   'Metallic element.',
                   ['metal', 'heavy metal', 'ductile']),
    'Ta': Molecule('Tantalum', 'Ta', 'solid', 181,
                   'Metallic element. Can be used for implants',
                   ['metal', 'inert to body fluids', 'ductile']),
    'W': Molecule('Tungsten', 'W', 'solid', 184, 
                   'Metallic element. Has the highest Melting- and Boiling-point of all natural elements.',
                   ['metal', 'heavy metal', 'extremely dense']),
    'Re': Molecule('Rhenium', 'Re', 'solid', 186,
                   'Metallic element. Not found in human bodies.',
                   ['metal', 'not known to be toxic']),
    'Os': Molecule('Osmium', 'Os', 'solid', 190,
                   'Metallic element. Has the highest density of all natural elements.',
                   ['metal', 'heavy metal', 'extremely dense']),
    'Ir': Molecule('Iridium', 'Ir', 'solid', 192, 
                   'Very dense metal. Considered the most corrosion-resistant element.',
                   ['metal']),
    'Pt': Molecule('Platinum', 'Pt', 'solid', 195, 
                   'One of the most precious and rare metals. Highly important for catalysis.',
                   ['metal', 'ductile']),
    'Au': Molecule('Gold', 'Au', 'solid', 197, 
                   'Precious metal. Used for many electrical applications.',
                   ['metal', 'excellent conductor', 'ductile']),
    'Hg': Molecule('Mercury', 'Hg', 'liquid', 201, 
                   'Metallic element. Liquid at standard conditions. Releases vapors.',
                   ['metal', 'heavy metal', 'very dense', 'extremely toxic']),
    'Tl': Molecule('Thallium', 'Tl', 'solid', 204, 
                   'Heavy metal. Similar to alkali metals',
                   ['metal', 'highly toxic']),
    'Pb': Molecule('Lead', 'Pb', 'solid', 207, 
                   'Metallic element.',
                   ['metal', 'heavy metal', 'very dense', 'highly toxic']),
    'Bi': Molecule('Bismuth', 'Bi', 'solid', 209, 
                   'Metallic element.',
                   ['metal', 'technically not stable']),

    ###########
    # SILICON #
    ###########
    'Si': Molecule('Silicon Atom', 'Si', 'solid', 28,
                   'Semiconductor element.',
                   ['metalloid', 'tetrahedral bonding']),
    'SiO2': Molecule('Silicon Dioxide', 'SiO₂', 'solid', 60,
                   'Silicon source. Very abundant mineral',
                   ['divers modifications']),

    ###############
    # RADIOACTIVE #
    ###############
    'C-14': Molecule('Carbon-14', 'C-14', 'solid', 14,
                      'Radioactive Isotope of Carbon. Decays.',
                      ['radioactive', 'light', 'decay_product: N', 'half_life: 30']),
    'Tc': Molecule ('Technetium atom', 'Tc', 'solid', 99,
                      'Technetium atom. Decays slowly.',
                      ['radioactive', 'synthetic', 'decay_product: Ru', 'half_life: 50']), 
    'U-238': Molecule('Uranium-238', 'U-238', 'solid', 238,
                      'Heavy radioactive element. Decays slowly.',
                      ['radioactive', 'heavy', 'decay_product: Th-234', 'half_life: 60']),
    'U-234': Molecule('Uranium-234', 'U-234', 'solid', 234,
                      'Heavy radioactive element. Decays slowly.',
                      ['radioactive', 'heavy', 'decay_product: Th-230', 'half_life: 60']),
    'U-240': Molecule('Uranium-240', 'U-240', 'solid', 240,
                      'Heavy radioactive element.',
                      ['radioactive', 'heavy', 'decay_product: Np-240', 'half_life: 20']),
    'U-236': Molecule('Uranium-236', 'U-236', 'solid', 236,
                      'Heavy radioactive element. Decays slowly.',
                      ['radioactive', 'heavy', 'decay_product: Th-232', 'half_life: 70']),
    'U-233': Molecule('Uranium-233', 'U-233', 'solid', 233,
                      'Heavy radioactive element. Decays slowly.',
                      ['radioactive', 'heavy', 'decay_product: Th-229', 'half_life: 60']),
    'U-237': Molecule('Uranium-237', 'U-237', 'solid', 237,
                      'Heavy radioactive element.',
                      ['radioactive', 'heavy', 'decay_product: Np-237', 'half_life: 30']),
    'U-235': Molecule('Uranium-235', 'U-235', 'solid', 235,
                      'Fissile uranium isotope. Can undergo fission.',
                      ['radioactive', 'decay_product: Th-231', 'half_life: 45']),
    'Am-241': Molecule('Americium-241', 'Am-241', 'solid', 241,
                       'Synthetic radioactive element.',
                       ['radioactive', 'synthetic', 'decay_product: U-237', 'half_life: 70']),
    'Pu-239': Molecule('Plutonium-239', 'Pu-239', 'solid', 239,
                       'Synthetic radioactive element.',
                       ['radioactive', 'synthetic', 'decay_product: U-235', 'half_life: 80']),
    'Pu-241': Molecule('Plutonium-241', 'Pu-241', 'solid', 241,
                       'Synthetic radioactive element.',
                       ['radioactive', 'synthetic', 'decay_product: Am-241', 'half_life: 80']),
    'Pu-242': Molecule('Plutonium-242', 'Pu-242', 'solid', 242,
                       'Synthetic radioactive element.',
                       ['radioactive', 'synthetic', 'decay_product: U-238', 'half_life: 80']),
    'Pu-244': Molecule('Plutonium-244', 'Pu-244', 'solid', 244,
                       'Synthetic radioactive element.',
                       ['radioactive', 'synthetic', 'decay_product: U-240', 'half_life: 80']),
    'Pu-240': Molecule('Plutonium-240', 'Pu-240', 'solid', 240,
                       'Synthetic radioactive element.',
                       ['radioactive', 'synthetic', 'decay_product: U-236', 'half_life: 80']),
    'Np-240': Molecule('Neptunium-240', 'Np-240', 'solid', 240,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Pu-240', 'half_life: 10']),
    'Np-237': Molecule('Neptunium-237', 'Np-237', 'solid', 237,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Pa-233', 'half_life: 80']),
    'Th-234': Molecule('Thorium-234', 'Th-234', 'solid', 234,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Pa-234', 'half_life: 20']),
    'Th-231': Molecule('Thorium-231', 'Th-231', 'solid', 231,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Pa-231', 'half_life: 20']),
    'Th-230': Molecule('Thorium-230', 'Th-230', 'solid', 230,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Ra-226', 'half_life: 40']),
    'Th-227': Molecule('Thorium-227', 'Th-227', 'solid', 227,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Fr-223', 'half_life: 30']),
    'Th-228': Molecule('Thorium-228', 'Th-228', 'solid', 228,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Ra-224', 'half_life: 60']),
    'Th-232': Molecule('Thorium-232', 'Th-232', 'solid', 232,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Ra-228', 'half_life: 100']),
    'Th-229': Molecule('Thorium-229', 'Th-229', 'solid', 229,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Ra-225', 'half_life: 50']),
    'Pa-234': Molecule('Protactinium-234', 'Pa-234', 'solid', 234,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: U-234', 'half_life: 10']),
    'Pa-231': Molecule('Protactinium-231', 'Pa-231', 'solid', 231,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Ra-227', 'half_life: 35']),
    'Pa-233': Molecule('Protactinium-233', 'Pa-233', 'solid', 233,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: U-233', 'half_life: 30']),
    'Ra-226': Molecule('Radium-226', 'Ra-226', 'solid', 226,
                       'Glowing radioactive element.',
                       ['radioactive', 'luminescent', 'decay_product: Rn-222', 'half_life: 35']),
    'Ra-224': Molecule('Radium-224', 'Ra-224', 'solid', 224,
                       'Glowing radioactive element.',
                       ['radioactive', 'luminescent', 'decay_product: Rn-220', 'half_life: 20']),
    'Ra-227': Molecule('Radium-227', 'Ra-227', 'solid', 227,
                       'Glowing radioactive element.',
                       ['radioactive', 'luminescent', 'decay_product: Ac-227', 'half_life: 20']),
    'Ra-228': Molecule('Radium-228', 'Ra-228', 'solid', 228,
                       'Glowing radioactive element.',
                       ['radioactive', 'luminescent', 'decay_product: Ac-228', 'half_life: 20']),
    'Ra-225': Molecule('Radium-225', 'Ra-225', 'solid', 225,
                       'Glowing radioactive element.',
                       ['radioactive', 'luminescent', 'decay_product: Ac-225', 'half_life: 20']),
    'Ra-221': Molecule('Radium-221', 'Ra-221', 'solid', 221,
                       'Glowing radioactive element.',
                       ['radioactive', 'luminescent', 'decay_product: At-217', 'half_life: 5']),
    'Fr-223': Molecule('Francium-223', 'Fr-223', 'solid', 223,
                       'Radioactive element.',
                       ['radioactive', 'decay_product: At-219', 'half_life: 10']),
    'Fr-221': Molecule('Francium-221', 'Fr-221', 'solid', 221,
                       'Radioactive element.',
                       ['radioactive', 'decay_product: Ra-221', 'half_life: 5']),
    'Ac-227': Molecule('Actinium-227', 'Ac-227', 'solid', 227,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Th-227', 'half_life: 40']),
    'Ac-228': Molecule('Actinium-228', 'Ac-228', 'solid', 228,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Th-228', 'half_life: 10']),
    'Ac-225': Molecule('Actinium-225', 'Ac-225', 'solid', 225,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Fr-221', 'half_life: 20']),
    'Rn-222': Molecule('Radon-222', 'Rn-222', 'gas', 222,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Po-218', 'half_life: 20', 'noble gas']),
    'Rn-220': Molecule('Radon-220', 'Rn-220', 'gas', 220,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Po-216', 'half_life: 5', 'noble gas']),
    'Rn-218': Molecule('Radon-218', 'Rn-218', 'gas', 218,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Pb-214', 'half_life: 1', 'noble gas']),
    'Rn-219': Molecule('Radon-219', 'Rn-219', 'gas', 219,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Bi-215', 'half_life: 1', 'noble gas']),
    'Rn-217': Molecule('Radon-217', 'Rn-217', 'gas', 217,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Bi-213', 'half_life: 1', 'noble gas']),
    'Po-218': Molecule('Polonium-218', 'Po-218', 'solid', 218,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: At-218', 'half_life: 5']),
    'Po-214': Molecule('Polonium-214', 'Po-214', 'solid', 214,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Tl-210', 'half_life: 1']),
    'Po-215': Molecule('Polonium-215', 'Po-215', 'solid', 215,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: At-215', 'half_life: 1']),
    'Po-213': Molecule('Polonium-213', 'Po-213', 'solid', 213,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Tl-209', 'half_life: 1']),
    'Po-216': Molecule('Polonium-216', 'Po-216', 'solid', 216,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Pb-212', 'half_life: 1']),
    'Po-210': Molecule('Polonium-210', 'Po-210', 'solid', 210,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Tl-206', 'half_life: 20']),
    'Po-211': Molecule('Polonium-211', 'Po-211', 'solid', 211,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Tl-207', 'half_life: 2']),
    'Po-212': Molecule('Polonium-212', 'Po-212', 'solid', 212,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Tl-208', 'half_life: 1']),
    'At-218': Molecule('Astatine-218', 'At-218', 'solid', 218,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Rn-218', 'half_life: 2', 'halogen']),
    'At-219': Molecule('Astatine-219', 'At-219', 'solid', 219,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Rn-219', 'half_life: 2', 'halogen']),
    'At-215': Molecule('Astatine-215', 'At-215', 'solid', 215,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Pb-211', 'half_life: 1', 'halogen']),
    'At-217': Molecule('Astatine-217', 'At-217', 'solid', 217,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Rn-217', 'half_life: 1', 'halogen']),
    'Pb-214': Molecule('Lead-214', 'Pb-214', 'solid', 214,
                       'Radioactive decay product.',
                       ['radioactive', 'heavy metal', 'decay_product: Bi-214', 'half_life: 7']),
    'Pb-212': Molecule('Lead-212', 'Pb-212', 'solid', 212,
                       'Radioactive decay product.',
                       ['radioactive', 'heavy metal', 'decay_product: Bi-212', 'half_life: 10']),
    'Pb-210': Molecule('Lead-210', 'Pb-210', 'solid', 210,
                       'Radioactive decay product.',
                       ['radioactive', 'heavy metal', 'decay_product: Bi-210', 'half_life: 20']),
    'Pb-209': Molecule('Lead-209', 'Pb-209', 'solid', 209,
                       'Radioactive decay product.',
                       ['radioactive', 'heavy metal', 'decay_product: Bi-209', 'half_life: 20']),
    'Pb-211': Molecule('Lead-211', 'Pb-211', 'solid', 211,
                       'Radioactive decay product.',
                       ['radioactive', 'heavy metal', 'decay_product: Bi-211', 'half_life: 10']),
    'Bi-214': Molecule('Bismuth-214', 'Bi-214', 'solid', 214,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Po-214', 'half_life: 7']),
    'Bi-212': Molecule('Bismuth-212', 'Bi-212', 'solid', 212,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Po-212', 'half_life: 10']),
    'Bi-210': Molecule('Bismuth-210', 'Bi-210', 'solid', 210,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Hg-206', 'half_life: 20']),
    'Bi-209': Molecule('Bismuth-209', 'Bi-209', 'solid', 209,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Tl', 'half_life: 3000']),
    'Bi-211': Molecule('Bismuth-211', 'Bi-211', 'solid', 211,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Po-211', 'half_life: 3']),
    'Bi-215': Molecule('Bismuth-215', 'Bi-215', 'solid', 215,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Po-215', 'half_life: 5']),
    'Bi-213': Molecule('Bismuth-213', 'Bi-213', 'solid', 213,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Po-213', 'half_life: 10']),
    'Tl-210': Molecule('Thallium-210', 'Tl-210', 'solid', 210,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Pb-210', 'half_life: 3']),
    'Tl-206': Molecule('Thallium-206', 'Tl-206', 'solid', 206,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Pb', 'half_life: 3']),
    'Tl-207': Molecule('Thallium-207', 'Tl-207', 'solid', 207,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Pb', 'half_life: 3']),
    'Tl-208': Molecule('Thallium-208', 'Tl-208', 'solid', 208,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Pb', 'half_life: 3']),
    'Tl-209': Molecule('Thallium-209', 'Tl-209', 'solid', 209,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Pb-209', 'half_life: 3']),
    'Hg-206': Molecule('Mercury-206', 'Hg-206', 'liquid', 206,
                       'Radioactive decay product.',
                       ['radioactive', 'decay_product: Po-210', 'half_life: 5']),

    ############
    # ISOTOPES #
    ############
    'H-2': Molecule('Deuterium', 'H-2', 'gas', 2,
                    'Heavy hydrogen isotope. Fuel for fusion.',
                    ['fusible', 'stable isotope', 'hydrogen isotope']),
    'H-3': Molecule('Tritium', 'H-3', 'gas', 3,
                    'Radioactive hydrogen isotope. Fusion fuel.',
                    ['radioactive', 'fusible', 'decay_product: He-3', 'half_life: 45', 'hydrogen isotope']),
    'He-3': Molecule('Helium-3', 'He-3', 'gas', 3,
                     'Light helium isotope. Rare fusion fuel.',
                     ['fusible', 'stable isotope', 'noble gas']),

}

# Define the game world
WORLD = {

#############
# CHAPTER I #
#############

    'Void': {
        'name': 'The Quantum Void',
        'description': 'You float in a dark expanse. Faint quantum fluctuations shimmer around you. You are H₂ - a hydrogen molecule, bonded to your twin. Your first quest is to synthesize water and Glucose.',
        'exits': {'east': 'Energy_Well', 'west': 'Antimatter_Zone'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (0, 0, 0),
        'hidden_commands': [],
        'enemies': [],
    },
    'Antimatter_Zone': {
        'name': 'Antimatter Zone',
        'description': 'Reality flickers here. Antimatter particles drift menacingly.',
        'exits': {'east': 'Void', 'north': 'Electric_Zone'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-1, 0, 0),
        'hidden_commands': [],
        'enemies': [
            AntimatterEnemy('Electron', 'e⁺')
        ],
        'enemy_reward': {
            'type': 'molecule', 
            'value': 'C',  
            'message': 'The antimatter dissipates, revealing a Carbon atom!'
        }
    },
    'Electric_Zone': {
        'name': 'Electric Zone',
        'description': 'Electric energy flashes all around you. The area feels totally overloaded.',
        'exits': {'south': 'Antimatter_Zone', 'west': 'Magnesium_Mine'},
        'items': ['energy', 'energy', 'energy', 'energy'],
        'required_state': 'plasma',
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-1, 1, 0),
        'hidden_commands': [],
        'enemies': [],
    },
    'Magnesium_Mine': {
        'name': 'Magnesium Mine',
        'description': 'An old shaft still full of magnesium ore',
        'exits': {'east': 'Electric_Zone'},
        'items': ['Mg', 'Mg', 'Mg', 'Mg'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-2, 1, 0),
        'hidden_commands': [],
        'enemies': [],
    },
    'Energy_Well': {
        'name': 'Energy Well',
        'description': 'A pulsing source of energy radiates warmth. You see an Energy Producer standing in the corner. ',
        'exits': {'west': 'Void', 'north': 'Oxygen_Chamber', 'south': 'Hydrogen_Chamber'},
        'items': ['energy', 'energy', 'energy', 'energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {
            'Energy_Producer': {
                'name': 'Energy Producer',
                'description': 'A complex apparatus that can produce Energy. The nightmare of every physicist.',
                'requires': 'C',
                'produces': ['energy', 'energy', 'energy', 'energy', 'energy', 'energy'],
                'contents': None
            }
        },
        'coords': (1, 0, 0),
        'hidden_commands': [],
        'enemies': []
    },
    'Hydrogen_Chamber': {
        'name': 'Hydrogen Chamber',
        'description': 'A chamber filled with H₂ molecules. You feel at home here.',
        'exits': {'north': 'Energy_Well'},
        'items': ['H2', 'H2'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (1, -1, 0),
        'hidden_commands': [],
        'enemies': []
    },
    'Oxygen_Chamber': {
        'name': 'Oxygen Chamber',
        'description': 'A chamber filled with O₂ molecules drifting lazily. They seem eager to react.',
        'exits': {'south': 'Energy_Well', 'east': 'Water_Realm', 'north': 'Ice_Cave'},
        'items': ['O2', 'O2'],
        'required_state': None,
        'hidden_exits': {'up': 'Narrow_Tunnel'},
        'apparatuses': {},
        'coords': (1, 1, 0),
        'hidden_commands': [],
        'enemies': []
    },
    'Narrow_Tunnel': {
        'name': 'Narrow Tunnel',
        'description': 'A very narrow tunnel. Where might it lead to?',
        'exits': {'down': 'Oxygen_Chamber', 'up': 'Ancient_Computer_Lab'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (1, 1, 0.5),
        'hidden_commands': [],
        'enemies': [],
        'hidden': True
    },
    'Water_Realm': {
        'name': 'Water Realm',
        'description': 'A vast ocean of H₂O molecules. Only liquids can navigate freely here.',
        'exits': {'west': 'Oxygen_Chamber', 'down': 'Deep_Water'},
        'items': ['H2O', 'H2O', 'H2O'],
        'required_state': 'liquid',
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (2, 1, 0),
        'hidden_commands': [],
        'enemies': []
    },
    'Deep_Water': {
        'name': 'Deep Water',
        'description': 'The deepest part of the water realm. Heavy Water molecules have settled here.',
        'exits': {'up': 'Water_Realm'},
        'items': ['D2O', 'D2O'],
        'required_state': 'liquid',
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (2, 1, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Ice_Cave': {
        'name': 'Ice Cave',
        'description': 'A frozen cavern. Only solids can exist here.',
        'exits': {'south': 'Oxygen_Chamber', 'north': 'Carbondioxide_Cavern'},
        'items': [],
        'required_state': 'solid',
        'hidden_exits': {},
        'apparatuses': {
            'Ice_Melter': {
                'name': 'Ice Melter',
                'description': 'A simple apparatus that can melt the ice around. But it is not working at the moment.',
                'requires': 'Cu',
                'produces': 'H2O',
                'contents': None
            }
        },
        'coords': (1, 2, 0),
        'hidden_commands': [],
        'enemies': []
    },
    'Ancient_Computer_Lab': {
        'name': 'Ancient Computer Laboratory',
        'description': 'Dusty computers line the walls. A screen flickers.',
        'exits': {'down': 'Narrow_Tunnel', 'west': 'Server_Room'},
        'items': ['Si'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (1, 1, 1),
        'hidden_commands': ['python.len'],
        'enemies': []
    },
    'Server_Room': {
        'name': 'Server Room',
        'description': 'The old servers are broken. You can salvage some materials from here.',
        'exits': {'east': 'Ancient_Computer_Lab'},
        'items': ['Cu', 'Cu', 'Cu'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (0, 1, 1),
        'hidden_commands': [],
        'enemies': []
    },
    'Carbondioxide_Cavern': {
        'name': 'Carbondioxide Cavern',
        'description': 'A small cavern separated from the rest of the world by eternal ice.',
        'exits': {'south': 'Ice_Cave', 'west': 'Radioactive_Realm'},
        'items': ['CO2', 'CO2', 'CO2', 'CO2', 'CO2', 'CO2', 'CO2', 'CO2'],
        'required_state': None,
        'hidden_exits': {'down': 'Western_Wall_Room'},
        'apparatuses': {},
        'coords': (1, 3, 0),
        'hidden_commands': [],
        'enemies': []
    },
    'Radioactive_Realm': {
        'name': 'Radioactive Realm',
        'description': 'Light radioactivity can be sensed everywhere here. Maybe you can also use radiation in here?!',
        'exits': {'east': 'Carbondioxide_Cavern', 'south': 'Dark_Matter_Chamber'},
        'items': ['H-3', 'H-3'],
        'required_state': None,
        'hidden_exits': {'west': 'Decontamination_Sluice'},
        'apparatuses': {},
        'coords': (0, 3, 0),
        'hidden_commands': [],
        'enemies': []
    },
    'Dark_Matter_Chamber': {
        'name': 'Dark Matter Chamber',
        'description': 'An oppressive presence fills this space. Something invisible lurks here.',
        'exits': {'north': 'Radioactive_Realm'},
        'items': ['energy', 'energy', 'energy', 'energy', 'energy'],
        'required_state': None,
        'hidden_exits': {'south': 'Greenhouse'},
        'apparatuses': {},
        'coords': (0, 2, 0),
        'hidden_commands': [],
        'enemies': [
            DarkMatterEnemy('Dark Matter Wisp', 15),
        ],
        'enemy_reward': {
            'type': 'hidden_exit',
            'value': None,
            'message': 'As the dark matter fades, a hidden passage appears!'
        }
    },
    'Greenhouse': {
        'name': 'Greenhouse',
        'description': 'An ancient greenhouse. You observe a machine. It still seems to work.',
        'exits': {'north': 'Dark_Matter_Chamber'},
        'items': ['energy', 'energy', 'energy', 'energy', 'energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {
            'Vending_Machine': {
                'name': 'Vending Machine',
                'description': 'A plant-based vending machine.',
                'requires': 'He',
                'produces': 'Chlorophyll-a',
                'contents': None
            }
        },
        'coords': (0, 1, 0),
        'hidden_commands': [],
        'enemies': [],
        'hidden': True
    },
    'Decontamination_Sluice': {
        'name': 'Decontamination Sluice',
        'description': 'A room with apparatuses that decontaminate radiation. Normally such sluices are only installed in laboratories...',
        'exits': {'west': 'Observation_Room', 'east': 'Radioactive_Realm'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-1, 3, 0),
        'hidden_commands': [],
        'enemies': [],
        'hidden': True
    },
    'Observation_Room': {
        'name': 'Observation Room',
        'description': 'An observatory chamber. A big window allows to watch a room to the south. You can´t really see anything from your perspective.',
        'exits': {'east': 'Decontamination_Sluice', 'west': 'Long_Hallway1'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-2, 3, 0),
        'hidden_commands': ['python.list'],
        'enemies': []
    },
    'Long_Hallway1': {
        'name': 'Long Hallway',
        'description': 'A long and dark hallway. It has long been abandoned. Only few traces of human breathing remain. A door to the north is locked.',
        'exits': {'east': 'Observation_Room', 'south': 'Long_Hallway2'},
        'items': ['CO2'],
        'required_state': None,
        'hidden_exits': {'north': 'Long_Hallway3'},
        'apparatuses': {},
        'coords': (-3, 3, 0),
        'hidden_commands': [],
        'enemies': []
    },
    'Long_Hallway2': {
        'name': 'Long Hallway',
        'description': 'A light flickers faintly. An evil presence can be sensed from here. Something seems to have burned here.',
        'exits': {'east': 'Ancient_Laboratory', 'north': 'Long_Hallway1'},
        'items': ['C'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-3, 2, 0),
        'hidden_commands': [],
        'enemies': []
    },
    'Ancient_Laboratory': {
        'name': 'Ancient Laboratory',
        'description': 'An ancient testing facility. In a dark corner of the room, you sense the presence of anti-matter.',
        'exits': {'west': 'Long_Hallway2'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-2, 2, 0),
        'hidden_commands': [],
        'enemies': [AntimatterEnemy('Proton', 'p⁻')
        ],
        'enemy_reward': {
            'type': 'molecule',
            'value': 'Si',
            'message': 'The antimatter dissipates, revealing a Silicon atom!'
        }
    },

##############
# CHAPTER II #
##############

    'Long_Hallway3': {
        'name': 'Long Hallway',
        'description': 'The hallway starts to seem very familiar...',
        'exits': {'west': 'Anteroom', 'south': 'Long_Hallway1', 'north': 'Long_Hallway4'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-3, 4, 0),
        'hidden_commands': [],
        'enemies': []
    },
    'Long_Hallway4': {
        'name': 'Long Hallway',
        'description': 'It is very dark in here. A light breeze rushes through the passage.',
        'exits': {'north': 'Long_Hallway5', 'south': 'Long_Hallway3'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-3, 5, 0),
        'hidden_commands': [],
        'enemies': [],
    },
    'Long_Hallway5': {
        'name': 'Long Hallway',
        'description': 'The hallway continues. You can make out another lab door.',
        'exits': {'north': 'Long_Hallway6', 'south': 'Long_Hallway4', 'east': 'Organic_Lab_III'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-3, 6, 0),
        'hidden_commands': [],
        'enemies': [],
    },
    'Long_Hallway6': {
        'name': 'Long Hallway',
        'description': 'You find yourself in a very long and dark hallway.',
        'exits': {'north': 'Staircase2', 'south': 'Long_Hallway5', 'west': 'Medicinal_Lab'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-3, 7, 0),
        'hidden_commands': [],
        'enemies': [],
    },
    'Anteroom': {
        'name': 'Anteroom',
        'description': 'A small room with a glass door leading to a laboratory. Dark matter beasts blocks your path.',
        'exits': {'east': 'Long_Hallway3'},
        'items': [],
        'required_state': None,
        'hidden_exits': {'west': 'Teleporter_Room'},
        'apparatuses': {},
        'coords': (-4, 4, 0),
        'hidden_commands': [],
        'enemies': [
            DarkMatterEnemy('Dark Matter Beast', 30),
            DarkMatterEnemy('Dark Matter Beast', 33),
        ],
        'enemy_reward': {
            'type': 'hidden_exit',
            'value': None,
            'message': 'The last dark matter fades. You are now able to enter the laboratory.'
        }
    },
    'Teleporter_Room': {
        'name': 'Teleporter Room',
        'description': 'You enter the laboratory. A strange and futuristic apparatus hums in the corner. It seems to be functional.',
        'exits': {'east': 'Anteroom'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {
            'Teleporter': {
                'name': 'Teleporter',
                'description': 'A complex apparatus that produces strange matter in order to teleport other matter.',
                'requires': 'Pt',
                'produces': 'StrangeMatter',
                'contents': None
            }
        },
        'coords': (-5, 4, 0),
        'hidden_commands': [],
        'enemies': [],
        'hidden': True
    },
    'Organic_Lab_III': {
        'name': 'Organic Lab III',
        'description': 'You enter the laboratory. Old and dirty flasks lie all around the benches and floor. One seems intact.',
        'exits': {'west': 'Long_Hallway5'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {
            'Flask': {
                'name': 'Flask',
                'description': 'An Erlenmeyer flask filled with a liquid. According to the labelling it should be some reducing agent.',
                'requires': 'Ribose',
                'produces': 'Deoxyribose',
                'contents': None
            }
        },
        'coords': (-2, 6, 0),
        'hidden_commands': [],
        'enemies': []
    },
    'Medicinal_Lab': {
        'name': 'Medicinal Lab',
        'description': 'A run down laboratory with many machines in it. One shows a functional status LED. Might be worth a try.',
        'exits': {'east': 'Long_Hallway6', 'west': 'Nuclear_Medicinal_Lab'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {
            'Blood_Analyzer': {
                'name': 'Blood Analyzer',
                'description': 'Ancient civilizations have used such apparatuses to measure vital parameters.',
                'requires': 'He',
                'produces': 'Heme',
                'contents': None
            }
        },
        'coords': (-4, 7, 0),
        'hidden_commands': [],
        'enemies': []
    },
    'Nuclear_Medicinal_Lab': {
        'name': 'Nuclear Medicinal Lab',
        'description': 'A foundation in the floor reveals that a huge structure or machine had been installed here.',
        'exits': {'east': 'Medicinal_Lab'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-5, 7, 0),
        'hidden_commands': [],
        'enemies': [
            AntimatterEnemy('Neutron', 'ň'),
        ],
        'enemy_reward': {
            'type': 'molecule',
            'value': 'U-238',
            'message': 'The antimatter annihilation reveals a Uranium isotope. Be careful not to pick it up thoughtlessly.'
        }
    },
    'Staircase2': {
        'name': 'Staircase',
        'description': 'You reach the bottom of the stairs.',
        'exits': {'south': 'Long_Hallway6', 'up': 'Staircase1'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-3, 8, 0),
        'hidden_commands': [],
        'enemies': [],
    },
    'Forest_Clearing': {
        'name': 'Forest Clearing',
        'description': 'You are on a small field surrounded by trees. You feel oddly refreshed. Your second quest is to synthesize Deoxyribose. You will need to find a way to progress in this area',
        'exits': {'north': 'Forest'},
        'items': ['H2'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-8, -7, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Forest': {
        'name': 'Forest',
        'description': 'As you drift into the forest, it becomes deeper and darker.',
        'exits': {'south': 'Forest_Clearing', 'east': 'Deep_Forest'},
        'items': ['Na', 'Na'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-8, -6, 1),
        'hidden_commands': [],
        'enemies': [
            DarkMatterEnemy('DarkMatterWisp', 15),
        ],
        'enemy_reward': {
            'type': 'molecule',
            'value': 'Br2',
            'message': 'After the dark matter is defeated you realize a bromine molecule left behind by it.'
        }
    },
    'Deep_Forest': {
        'name': 'Deep Forest',
        'description': 'You find yourself in a forest. The leaves absorb practically all light, making the surroundings very, very dark.',
        'exits': {'west': 'Forest'},
        'items': [],
        'required_state': None,
        'hidden_exits': {'east': 'Forest2', 'north': 'Cave'},
        'apparatuses': {},
        'coords': (-7, -6, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Cave': {
        'name': 'Cave',
        'description': 'You enter a small cave. It has filled with poisonous gas over time. You see a steep path leading downward.',
        'exits': {'south': 'Deep_Forest', 'down': 'Secret_Hideout'},
        'items': ['CO', 'CaCO3', 'CaCO3'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-7, -5, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Secret_Hideout': {
        'name': 'Secret Hideout',
        'description': 'A small room has been carved out of the stone. A small apparatus hums in the corner.',
        'exits': {'up': 'Cave'},
        'items': ['KBr', 'KBr', 'KBr', 'KBr'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {
            'Bromation_Device': {
                'name': 'Bromation Device (Methane)',
                'description': 'A device that can be used for bromation of methane.',
                'requires': 'Br2',
                'produces': 'Br',
                'contents': None
            }
        },
        'coords': (-7, -5, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Forest2': {
        'name': 'Forest',
        'description': 'The forest gradually becomes lighter again.',
        'exits': {'south': 'Passageway', 'west': 'Deep_Forest', 'east': 'Field3', 'north': 'Forest3'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-6, -6, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Forest3': {
        'name': 'Forest',
        'description': 'You appear to be at the edge of the forest now. The sun shines through the leaves.',
        'exits': {'south': 'Forest2', 'east': 'Field2', 'north': 'Forest4'},
        'items': ['energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-6, -5, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Forest4': {
        'name': 'Forest',
        'description': 'In the distance a plantation like grove appears.',
        'exits': {'south': 'Forest3', 'east': 'Field1', 'north': 'Banana_Grove'},
        'items': ['energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-6, -4, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Banana_Grove': {
        'name': 'Banana Grove',
        'description': 'Between the naturally grown trees a large number of banana trees stands here.',
        'exits': {'south': 'Forest4'},
        'items': ['Butanol'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-6, -3, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Passageway': {
        'name': 'Passageway',
        'description': 'A narrow passage between two rocks. It leads into a dark shaft.',
        'exits': {'south': 'Gold_Mine', 'north': 'Forest2'},
        'items': ['H2SO4', 'H2SO4'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-6, -7, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Gold_Mine': {
        'name': 'Gold_Mine',
        'description': 'An ancient mine shaft. Gold nuggets lie around. Seemingly someone has lost them here for some reason.',
        'exits': {'north': 'Passageway'},
        'items': ['Au', 'Au', 'Au', 'Au', 'Au'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-6, -8, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Field1': {
        'name': 'Field',
        'description': 'The landscape opens up into a large field.',
        'exits': {'south': 'Field2', 'west': 'Forest4', 'east': 'Sugar_Cane_Field'},
        'items': ['Br2'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-5, -4, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Field2': {
        'name': 'Field',
        'description': 'The landscape opens up into a large field.',
        'exits': {'south': 'Field3', 'west': 'Forest3', 'east': 'Field5', 'north': 'Field1'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-5, -5, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Field3': {
        'name': 'Field',
        'description': 'The landscape opens up into a large field.',
        'exits': {'west': 'Forest2', 'north': 'Field2'},
        'items': ['energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-5, -6, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Field5': {
        'name': 'Field',
        'description': 'You reside in the middle of the field, sround you just grass and a heavy breeze.',
        'exits': {'south': 'Hut', 'west': 'Field2', 'east': 'Steep_Hill', 'north': 'Sugar_Cane_Field'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-4, -5, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Sugar_Cane_Field': {
        'name': 'Sugar Cane Field',
        'description': 'Again this appearance of a cultivated landscape. Sugar cane grows here.',
        'exits': {'west': 'Field1', 'south': 'Field5'},
        'items': ['Glucose'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-4, -4, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Hut': {
        'name': 'Hut',
        'description': 'A small wooden hut. A familiar apparatus hums in the corner.',
        'exits': {'north': 'Field5'},
        'items': ['Na'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {
            'Bromation_Device': {
                'name': 'Bromation Device (Ethane)',
                'description': 'A device that can be used for bromation of Ethane.',
                'requires': 'Br2',
                'produces': 'Br',
                'contents': None
            }
        },
        'coords': (-4, -6, 1),
        'hidden_commands': [],
        'enemies': []
    },
    'Steep_Hill': {
        'name': 'Steep Hill',
        'description': 'A steep hill rises from here.',
        'exits': {'west': 'Field5', 'north': 'Plateau'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-3, -5, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Plateau': {
        'name': 'Plateau',
        'description': 'The hill reaches a plateau. A waterfall rushes from somewhere above, forming a curtain of water before an exit in the stone wall around you. Dark matter has settled here.',
        'exits': {'south': 'Steep_Hill', 'north': 'Waterfall'},
        'items': ['Na', 'Na'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-3, -4, 1),
        'hidden_commands': [],
        'enemies': [
            DarkMatterEnemy('DarkMatterGloom', 23),
        ],
        'enemy_reward': {
            'type': 'molecule',
            'value': 'H3PO4',
            'message': 'The dark matter disappears. You find a Phosphoric acid molecule.'
        }
    },
    'Waterfall': {
        'name': 'Waterfall',
        'description': 'You are now inside the waterfall. As a liquid you can traverse through.',
        'exits': {'south': 'Plateau', 'north': 'Pond'},
        'items': [],
        'required_state': 'liquid',
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-3, -3, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Pond': {
        'name': 'Pond',
        'description': 'A small pond. The water seems polluted.',
        'exits': {'south': 'Waterfall', 'north': 'Brook1'},
        'items': ['S8'],
        'required_state': 'liquid',
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-3, -2, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Brook1': {
        'name': 'Brook',
        'description': 'A small brook. The stream is very light.',
        'exits': {'south': 'Pond', 'north': 'Field6', 'west': 'Brook2', 'east': 'Field7'},
        'items': ['H2SO4'],
        'required_state': 'liquid',
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-3, -1, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Brook2': {
        'name': 'Brook',
        'description': 'You follow the brook, but your path is blocked by anti matter.',
        'exits': {'east': 'Brook1'},
        'items': [],
        'required_state': 'liquid',
        'hidden_exits': {'west': 'Brook3'},
        'apparatuses': {},
        'coords': (-4, -1, 1),
        'hidden_commands': [],
        'enemies': [
            AntimatterEnemy('Neutrino', 'ν'),
        ],
        'enemy_reward': {
            'type': 'hidden_exit',
            'value': None,
            'message': 'The path is now free.'
        }
    },
    'Brook3': {
        'name': 'Brook',
        'description': 'A small brook. The stream is very light.',
        'exits': {'north': 'Brook4', 'east': 'Brook2'},
        'items': [],
        'required_state': 'liquid',
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-5, -1, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Brook4': {
        'name': 'Brook',
        'description': 'A small brook. The stream is very light.',
        'exits': {'north': 'Brook5', 'south': 'Brook3'},
        'items': [],
        'required_state': 'liquid',
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-5, 0, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Brook5': {
        'name': 'Brook',
        'description': 'A small brook. The stream becomes stronger.',
        'exits': {'west': 'Brook6', 'south': 'Brook4'},
        'items': [],
        'required_state': 'liquid',
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-5, 1, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Brook6': {
        'name': 'Brook',
        'description': 'An entrance becomes visible.',
        'exits': {'west': 'Grotto', 'east': 'Brook5'},
        'items': [],
        'required_state': 'liquid',
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-6, 1, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Grotto': {
        'name': 'Grotto',
        'description': 'A small and damp grotto. Precious metals have gathered here.',
        'exits': {'east': 'Brook6'},
        'items': ['Au', 'Au', 'Au', 'Au', 'Si', 'Si', 'Pt'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-7, 1, 1),
        'hidden_commands': ['python.teleport'],
        'enemies': [],
    },
    'Field6': {
        'name': 'Field',
        'description': 'The field near the brook is very damp. If you had considerable mass you would probably sink here.',
        'exits': {'east': 'Forecourt', 'south': 'Brook1'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-3, 0, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Field7': {
        'name': 'Field',
        'description': 'The field near the brook is very damp. If you had considerable mass you would probably sink here.',
        'exits': {'west': 'Brook1', 'north': 'Forecourt'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-2, -1, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Forecourt': {
        'name': 'Forecourt',
        'description': 'A paved space in front of a large building and a smaller one to its side.',
        'exits': {'east': 'Side_Building', 'north': 'Lobby', 'west': 'Field6', 'south': 'Field7'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-2, 0, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Lobby': {
        'name': 'Lobby',
        'description': 'A very run down lobby. However, even in its heyday it must not have been very impressive.',
        'exits': {'north': 'Lab_Hallway1', 'south': 'Forecourt'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-2, 1, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Side_Building': {
        'name': 'Side Building',
        'description': 'More a shack than a building. Sodium traces can be found here.',
        'exits': {'west': 'Forecourt', 'south': 'Workshop'},
        'items': ['Na'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-1, 0, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Workshop': {
        'name': 'Workshop',
        'description': 'Remains of machinery lie all around the room. One seems to work.',
        'exits': {'north': 'Side_Building'},
        'items': ['Fe', 'Fe', 'H2SO4'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {
            'Bromation_Device': {
                'name': 'Bromation Device (Hexane)',
                'description': 'A device that can be used for bromation of Hexane.',
                'requires': 'Br2',
                'produces': 'Br',
                'contents': None
            }
        },
        'coords': (-1, -1, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Lab_Hallway1': {
        'name': 'Lab Hallway',
        'description': 'A very uninviting and long, dark Hallway. Occasionally lab doors interrupt the plain, white walls.',
        'exits': {'south': 'Lobby', 'north': 'Lab_Hallway2', 'west': 'Biochemistry_Lab'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-2, 2, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Lab_Hallway2': {
        'name': 'Lab Hallway',
        'description': 'A very uninviting and long, dark Hallway. Occasionally lab doors interrupt the plain, white walls.',
        'exits': {'east': 'Organic_Lab_I', 'north': 'Lab_Hallway3', 'south': 'Lab_Hallway1'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-2, 3, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Lab_Hallway3': {
        'name': 'Lab Hallway',
        'description': 'A light flickers as dark matter assembles next to you.',
        'exits': {'west': 'Lab_Hallway4', 'south': 'Lab_Hallway2'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-2, 4, 1),
        'hidden_commands': [],
        'enemies': [
            DarkMatterEnemy('DarkMatterWisp', 15),
        ],
        'enemy_reward': {
            'type': 'molecule',
            'value': 'Ethyleneoxide',
            'message': 'The dark matter disappears. You find an interesting molecule.'
        }
    },
    'Lab_Hallway4': {
        'name': 'Lab Hallway',
        'description': 'A very uninviting and long, dark Hallway. Occasionally lab doors interrupt the plain, white walls.',
        'exits': {'east': 'Lab_Hallway3', 'north': 'Lab_Hallway5', 'west': 'Large_Water_Tank'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-3, 4, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Lab_Hallway5': {
        'name': 'Lab Hallway',
        'description': 'A very uninviting and long, dark Hallway. Occasionally lab doors interrupt the plain, white walls.',
        'exits': {'south': 'Lab_Hallway4', 'north': 'Lab_Hallway6'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-3, 5, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Lab_Hallway6': {
        'name': 'Lab Hallway',
        'description': 'A very uninviting and long, dark Hallway. Occasionally lab doors interrupt the plain, white walls.',
        'exits': {'south': 'Lab_Hallway5', 'north': 'Safety_Room', 'east': 'Lab_Hallway7', 'west': 'Anorganic_Lab1'},
        'items': ['CrCl3', 'CrCl3'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-3, 6, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Lab_Hallway7': {
        'name': 'Lab Hallway',
        'description': 'A very uninviting and long, dark Hallway. Occasionally lab doors interrupt the plain, white walls.',
        'exits': {'north': 'Small_Laboratory', 'west': 'Lab_Hallway6', 'east': 'Lab_Hallway8'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-2, 6, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Lab_Hallway8': {
        'name': 'Lab Hallway',
        'description': 'A very uninviting and long, dark Hallway. Occasionally lab doors interrupt the plain, white walls.',
        'exits': {'east': 'Lab_Hallway9', 'west': 'Lab_Hallway7'},
        'items': ['H3PO4'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-1, 6, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Lab_Hallway9': {
        'name': 'Lab Hallway',
        'description': 'A very uninviting and long, dark Hallway. Occasionally lab doors interrupt the plain, white walls.',
        'exits': {'south': 'Lab_Hallway10', 'north': 'Nuclear_Lab', 'west': 'Lab_Hallway8'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (0, 6, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Lab_Hallway10': {
        'name': 'Lab Hallway',
        'description': 'A very uninviting and long, dark Hallway. Occasionally lab doors interrupt the plain, white walls.',
        'exits': {'south': 'Lab_Hallway11', 'north': 'Lab_Hallway9'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (0, 5, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Lab_Hallway11': {
        'name': 'Lab Hallway',
        'description': 'A very uninviting and long, dark Hallway. Occasionally lab doors interrupt the plain, white walls.',
        'exits': {'south': 'Organic_Lab_II', 'north': 'Lab_Hallway10', 'west': 'Enhancement_Room'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (0, 4, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Biochemistry_Lab': {
        'name': 'Biochemistry Lab',
        'description': 'An ancient biochemical laboratory.',
        'exits': {'east': 'Lab_Hallway1'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {
            'Fermenter': {
                'name': 'Fermenter',
                'description': 'A device for producing alcohol. What could have been the original purpose of such a device?.',
                'requires': 'Glucose',
                'produces': ['Ethanol', 'Ethanol', 'CO2', 'CO2'],
                'contents': None
            }
        },
        'coords': (-3, 2, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Organic_Lab_I': {
        'name': 'Organic Lab I',
        'description': 'A small organic lab. A bromation apparatus hums in the corner.',
        'exits': {'west': 'Lab_Hallway2'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {
            'Bromation_Device': {
                'name': 'Bromation Device (Octane)',
                'description': 'A device that can be used for bromation of Octane.',
                'requires': 'Br2',
                'produces': 'Br',
                'contents': None
            }
        },
        'coords': (-1, 3, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Large_Water_Tank': {
        'name': 'Large Water Tank',
        'description': 'Nearly the whole room is filled with water.',
        'exits': {'east': 'Lab_Hallway4'},
        'items': ['Neutrino'],
        'required_state': 'liquid',
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-4, 4, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Anorganic_Lab1': {
        'name': 'Anorganic Lab',
        'description': 'A large anorganic lab room. A dark presence lurks around here.',
        'exits': {'west': 'Anorganic_Lab2', 'east': 'Lab_Hallway6'},
        'items': ['Na'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-4, 6, 1),
        'hidden_commands': [],
        'enemies': [
            DarkMatterEnemy('DarkMatterGloom', 25),
        ],
        'enemy_reward': {
            'type': 'molecule',
            'value': 'Na',
            'message': 'The dark matter disappears. You find an interesting molecule.'
        }
    },
    'Anorganic_Lab2': {
        'name': 'Anorganic Lab',
        'description': 'A large anorganic lab room.',
        'exits': {'east': 'Anorganic_Lab1'},
        'items': ['Br2', 'H3PO4', 'H3PO4'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-5, 6, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Small_Laboratory': {
        'name': 'Small Laboratory',
        'description': 'A small lab. Another bromation apparatus hums in the corner.',
        'exits': {'south': 'Lab_Hallway7'},
        'items': ['Ethyleneoxide'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {
            'Bromation_Device': {
                'name': 'Bromation Device (Decane)',
                'description': 'A device that can be used for bromation of Decane.',
                'requires': 'Br2',
                'produces': 'Br',
                'contents': None
            }
        },
        'coords': (-2, 7, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Nuclear_Lab': {
        'name': 'Nuclear Lab',
        'description': 'A sterile laboratory. A strange apparatus hums in the corner.',
        'exits': {'south': 'Lab_Hallway9'},
        'items': ['C', 'C', 'C', 'Neutron', 'Pu-241'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {
            'Uranium_Reactor': {
                'name': 'Uranium Reactor',
                'description': 'A complex apparatus that can transform uranium.',
                'requires': 'U-238',
                'produces': ['H2O2', 'H2O2'],
                'contents': None
            }
        },
        'coords': (0, 7, 1),
        'hidden_commands': [],
        'enemies': []
    },
    'Organic_Lab_II': {
        'name': 'Organic Lab II',
        'description': 'An ancient organic laboratory.',
        'exits': {'north': 'Lab_Hallway11', 'south': 'Storage_Room'},
        'items': ['Formaldehyde'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (0, 3, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Storage_Room': {
        'name': 'Storage Room',
        'description': 'Chemicals have been stored here. Most bottles, however, were shattered a long time ago..',
        'exits': {'north': 'Organic_Lab_II'},
        'items': ['Na', 'Na', 'Na', 'Octanol'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (0, 2, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Enhancement_Room': {
        'name': 'Enhancement Room',
        'description': 'A flickering light enlightens the room. A complex looking apparatus stands in the corner.',
        'exits': {'east': 'Lab_Hallway11'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {
            'Damage_Enhancer': {
                'name': 'Damage Enhancer',
                'description': 'An apparatus that can enhance your combat capabilities.',
                'requires': 'Au',
                'produces': ['enhancement_token'],
                'enhancement_type': 'damage',
                'min_damage_boost': 2,
                'max_damage_boost': 1,
                'gold_required': 3,
                'gold_inserted': 0,
                'contents': None
            }
        },
        'coords': (-1, 4, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Safety_Room': {
        'name': 'Safety Room',
        'description': 'A safety decontamination room. An air shaft spans the whole length of the rooms floor',
        'exits': {'north': 'Staircase1', 'south': 'Lab_Hallway6'},
        'items': [],
        'required_state': 'solid',
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-3, 7, 1),
        'hidden_commands': [],
        'enemies': [],
    },
    'Staircase1': {
        'name': 'Staircase',
        'description': 'A staircase leading to a lower floor of the building',
        'exits': {'down': 'Staircase2', 'south': 'Safety_Room'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-3, 8, 1),
        'hidden_commands': [],
        'enemies': [],
    },


###############
# CHAPTER III #
###############

    'Cemetery_Gate': {
        'name': 'Cemetery Gate',
        'description': 'The main gate of the cemetery. An iron arch reads: "Rest in Molecular Peace. Your third quest will be to find the four DNA-bases. You will need to synthesize one of them."',
        'exits': {'west': 'Gravel_Path1'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (7, -5, 1),
        'hidden_commands': [],
        'enemies': []
    },
    'Grave_I': {
        'name': 'Grave I',
        'description': 'The first grave. Dark matter hovers above it, guarding something precious.',
        'exits': {'north': 'Gravel_Path1'},
        'items': ['Adenine', 'Adenine'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (6, -6, 1),
        'hidden_commands': [],
        'enemies': [
            DarkMatterEnemy('Dark Matter Wisp', 18)
        ],
        'enemy_reward': {
            'type': 'molecule',
            'value': 'CO2',
            'message': 'The dark matter dissipates, leaving behind carbon dioxide!'
        }
    },
    'Gravel_Path1': {
        'name': 'Gravel Path',
        'description': 'The path leads to the cemetery gate.',
        'exits': {'east': 'Cemetery_Gate', 'south': 'Grave_I', 'west': 'Gravel_Path2'},
        'items': ['C'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (6, -5, 1),
        'hidden_commands': [],
        'enemies': []
    },
    'Grave_II': {
        'name': 'Grave II',
        'description': 'An important-looking grave. Dark matter swirls protectively around it.',
        'exits': {'south': 'Gravel_Path2'},
        'items': ['C', 'C'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (5, -4, 1),
        'hidden_commands': [],
        'enemies': [
            DarkMatterEnemy('Dark Matter Wisp', 18)
        ],
        'enemy_reward': {
            'type': 'molecule',
            'value': 'Guanine',
            'message': 'The dark matter fades, revealing Guanine!'
        }
    },
    'Gravel_Path2': {
        'name': 'Gravel Path',
        'description': 'Silicon dioxide deposits glitter in the gravel.',
        'exits': {'west': 'Eastern_Bend', 'east': 'Gravel_Path1', 'north': 'Grave_II'},
        'items': ['SiO2', 'SiO2'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (5, -5, 1),
        'hidden_commands': [],
        'enemies': []
    },
    'First_Southern_Bend': {
        'name': 'First Southern Bend',
        'description': 'The path curves, leading toward more graves.',
        'exits': {'north': 'Cemetery_Part_II', 'west': 'Gravel_Path3'},
        'items': ['energy', 'energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (4, -7, 1),
        'hidden_commands': [],
        'enemies': []
    },
    'Cemetery_Part_II': {
        'name': 'Cemetery Part II',
        'description': 'More gravestones. Some are so old their inscriptions are illegible.',
        'exits': {'north': 'Eastern_Bend', 'south': 'First_Southern_Bend'},
        'items': ['HNO3'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (4, -6, 1),
        'hidden_commands': [],
        'enemies': []
    },
    'Eastern_Bend': {
        'name': 'Eastern Bend',
        'description': 'The path curves eastward.',
        'exits': {'east': 'Gravel_Path2', 'south': 'Cemetery_Part_II'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (4, -5, 1),
        'hidden_commands': [],
        'enemies': []
    },
    'Gravel_Path3': {
        'name': 'Gravel Path',
        'description': 'The path leads further.',
        'exits': {'west': 'Gravel_Path4', 'east': 'First_Southern_Bend'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (3, -7, 1),
        'hidden_commands': [],
        'enemies': []
    },
    'Gravel_Path4': {
        'name': 'Gravel Path',
        'description': 'Although the cemetery is ancient death still seems to be all around you.',
        'exits': {'west': 'Second_Southern_Bend', 'east': 'Gravel_Path3', 'south': 'Grave_III'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (2, -7, 1),
        'hidden_commands': [],
        'enemies': []
    },
    'Grave_III': {
        'name': 'Grave III',
        'description': 'A grave marker reads: "Here lies knowledge."',
        'exits': {'north': 'Gravel_Path4'},
        'items': ['Uracil'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (2, -8, 1),
        'hidden_commands': [],
        'enemies': []
    },
    'Cemetery_Exit': {
        'name': 'Cemetery Exit',
        'description': 'The northern exit of the cemetery. A crystal barrier blocks the path to the north.',
        'exits': {'west': 'Small_Place'},
        'items': ['HCl', 'HCl'],
        'required_state': None,
        'hidden_exits': {'north': 'Paved_Way1'},
        'apparatuses': {},
        'coords': (2, -4, 1),
        'hidden_commands': [],
        'enemies': [
            CrystalEnemy('Crystal Barrier', 20)
        ],
        'enemy_reward': {
            'type': 'hidden_exit',
            'value': None,
            'message': 'The crystal barrier shatters, revealing the path!'
        }
    },
    'Gravel_Path5': {
        'name': 'Gravel Path',
        'description': 'A gravel path winding through the cemetery grounds.',
        'exits': {'south': 'Cemetery_Part_III', 'north': 'Small_Place'},
        'items': ['energy', 'energy', 'energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (1, -5, 1),
        'hidden_commands': [],
        'enemies': []
    },
    'Small_Place': {
        'name': 'Small Place',
        'description': 'A small place towards the far end of the cemetery.',
        'exits': {'south': 'Gravel_Path5', 'east': 'Cemetery_Exit'},
        'items': ['energy', 'energy', 'energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (1, -4, 1),
        'hidden_commands': ['python.spawn'],
        'enemies': []
    },
    'Cemetery_Part_III': {
        'name': 'Cemetery Part III',
        'description': 'Weathered gravestones stand in rows.',
        'exits': {'west': 'Grave_IV', 'south': 'Second_Southern_Bend', 'north': 'Gravel_Path5'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (1, -6, 1),
        'hidden_commands': [],
        'enemies': []
    },
    'Grave_IV': {
        'name': 'Grave IV',
        'description': 'An ancient grave with an evil aura. Dark matter has settled here.',
        'exits': {'east': 'Cemetery_Part_III'},
        'items': ['Cytosine'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (0, -6, 1),
        'hidden_commands': [],
        'enemies': [
            DarkMatterEnemy('Dark Matter Gloom', 25)
        ],
        'enemy_reward': {
            'type': 'molecule',
            'value': 'HCl',
            'message': 'The dark matter fades, revealing hydrochloric acid!'
        }
    },
    'Second_Southern_Bend': {
        'name': 'Second Southern Bend',
        'description': 'The path bends sharply here.',
        'exits': {'north': 'Cemetery_Part_III', 'east': 'Gravel_Path4'},
        'items': ['C'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (1, -7, 1),
        'hidden_commands': [],
        'enemies': []
    },
    
##############
# CHAPTER IV #
##############
    
    'Paved_Way1': {
        'name': 'Paved Way',
        'description': 'The path leads toward a small garden area. Your quest here is to synthesize ATP.',
        'exits': {'south': 'Cemetery_Exit', 'north': 'Paved_Way2'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (2, -3, 1),
        'hidden_commands': [],
        'enemies': [],
	    'hidden': True
    },
    'Paved_Way3': {
        'name': 'Paved Way',
        'description': 'The path runs alongside a wall.',
        'exits': {'south': 'Paved_Way2', 'north': 'Paved_Way4', 'east': 'Shed'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (2, -1, 1),
        'hidden_commands': [],
        'enemies': []
    },
    'Shed': {
        'name': 'Shed',
        'description': 'A small garden shed. Tools and old equipment lie scattered about.',
        'exits': {'west': 'Paved_Way3'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {
            'Oxidizer': {
                'name': 'Oxidizer',
                'description': 'A device that can oxidize certain molecules.',
                'requires': 'Deoxyribose',
                'produces': 'Ribose',
                'contents': None
            }
        },
        'coords': (3, -1, 1),
        'hidden_commands': [],
        'enemies': []
    },
    'Paved_Way2': {
        'name': 'Paved Way',
        'description': 'The path leads to a flower garden.',
        'exits': {'south': 'Paved_Way1', 'west': 'Flower_Garden', 'north': 'Paved_Way3'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (2, -2, 1),
        'hidden_commands': [],
        'enemies': []
    },
    'Flower_Garden': {
        'name': 'Flower Garden',
        'description': 'A once-beautiful garden, now overgrown. Phosphorus-rich plants grow here.',
        'exits': {'east': 'Paved_Way2'},
        'items': ['P4'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (1, -2, 1),
        'hidden_commands': ['python.energy'],
        'enemies': []
    },
    'Paved_Way4': {
        'name': 'Paved Way',
        'description': 'The paved path continues.',
        'exits': {'south': 'Paved_Way3', 'east': 'Paved_Way5'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (2, 0, 1),
        'hidden_commands': [],
        'enemies': []
    },
    'Crypt': {
        'name': 'Crypt',
        'description': 'A dark, ancient crypt. Stone coffins line the walls. The air is heavy with the weight of ages.',
        'exits': {'down': 'Labyrinth_Entrance', 'east': 'Paved_Way8'},
        'items': ['CO'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (1, 2, 1),
        'hidden_commands': [],
        'enemies': []
    },
    'Paved_Way8': {
        'name': 'Paved Way',
        'description': 'An old paved path, cracked and overgrown with weeds.',
        'exits': {'west': 'Crypt', 'east': 'Paved_Way7'},
        'items': ['Kr'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (2, 2, 1),
        'hidden_commands': [],
        'enemies': []
    },
    'Paved_Way7': {
        'name': 'Paved Way',
        'description': 'The paved path continues, leading between ancient structures.',
        'exits': {'south': 'Paved_Way6', 'west': 'Paved_Way8'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (3, 2, 1),
        'hidden_commands': [],
        'enemies': []
    },
    'Paved_Way6': {
        'name': 'Paved Way',
        'description': 'The path winds through what appears to be an old settlement.',
        'exits': {'south': 'Paved_Way5', 'north': 'Paved_Way7'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (3, 1, 1),
        'hidden_commands': [],
        'enemies': []
    },
    'Paved_Way5': {
        'name': 'Paved Way',
        'description': 'The path passes chapel with a broken down roof and windows of the same quality.',
        'exits': {'west': 'Paved_Way4', 'north': 'Paved_Way6', 'east': 'Chapel'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (3, 0, 1),
        'hidden_commands': [],
        'enemies': []
    },
    'Chapel': {
        'name': 'Chapel',
        'description': 'A small, abandoned chapel. Broken stained glass windows filter the sunlight.',
        'exits': {'west': 'Paved_Way5'},
        'items': ['energy', 'energy', 'energy', 'energy', 'energy', 'energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (4, 0, 1),
        'hidden_commands': [],
        'enemies': []
    },

#############
# CHAPTER V #
#############

    'Labyrinth_Entrance': {
        'name': 'Labyrinth Entrance',
        'description': 'A massive stone archway marks the entrance to an ancient labyrinth. The air smells of amino acids. You will need to find the 20 proteinogenic amino acids inside this structure.',
        'exits': {'east': 'Southern_Passage_A', 'north': 'Western_Wall_Room', 'up': 'Crypt'},
        'items': ['energy', 'energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (1, 2, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Southern_Passage_A': {
        'name': 'Southern Passage A',
        'description': 'A dimly lit corridor. Water drips from the ceiling.',
    'exits': {'west': 'Labyrinth_Entrance', 'east': 'Southern_Passage_B', 'north': 'Western_Hub'},
        'items': ['Glycine'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (2, 2, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Southern_Passage_B': {
        'name': 'Southern Passage B',
        'description': 'The passage continues eastward.',
        'exits': {'west': 'Southern_Passage_A', 'east': 'Southern_Junction'},
        'items': ['energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (3, 2, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Southern_Junction': {
        'name': 'Southern Junction',
        'description': 'A junction with passages leading in multiple directions.',
        'exits': {'west': 'Southern_Passage_B', 'north': 'Lower_Central_Chamber', 'east': 'Southern_Corridor'},
        'items': ['Proline'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (4, 2, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Southern_Corridor': {
        'name': 'Southern Corridor',
        'description': 'A narrow corridor with moss-covered walls.',
        'exits': {'west': 'Southern_Junction', 'east': 'Southern_Bend', 'north': 'Southern_Central_Room'},
        'items': ['energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (5, 2, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Southern_Bend': {
        'name': 'Southern Bend',
        'description': 'The corridor bends sharply here.',
        'exits': {'west': 'Southern_Corridor', 'north': 'Crossroads_Chamber', 'east': 'Southern_Alcove'},
        'items': ['Leucine'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (6, 2, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Southern_Alcove': {
        'name': 'Southern Alcove',
        'description': 'A small alcove. Ancient inscriptions cover the walls. They speak of a gruesome death.',
        'exits': {'west': 'Southern_Bend', 'north': 'Eastern_Middle_Room'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (7, 2, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Southeast_Corner': {
        'name': 'Southeast Corner',
        'description': 'The southeastern corner of the labyrinth.',
        'exits': {'north': 'Eastern_Alcove'},
        'items': ['Tryptophan'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (8, 2, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Western_Wall_Room': {
        'name': 'Western Wall Room',
        'description': 'A room along the western wall. The walls are unnaturally smooth.',
        'exits': {'south': 'Labyrinth_Entrance', 'north': 'Western_Gallery', 'up': 'Carbondioxide_Cavern'},
        'items': ['Valine'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (1, 3, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Western_Hub': {
        'name': 'Western Hub',
        'description': 'A small hub with multiple passages.',
        'exits': {'south': 'Southern_Passage_A', 'north': 'Western_Middle_Hub', 'east': 'Dead_End_Alcove'},
        'items': ['energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (2, 3, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Dead_End_Alcove': {
        'name': 'Dead End Alcove',
        'description': 'A small alcove tucked away. This is a dead end.',
        'exits': {'west': 'Western_Hub'},
        'items': ['Methionine'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (3, 3, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Lower_Central_Chamber': {
        'name': 'Lower Central Chamber',
        'description': 'A circular chamber with multiple exits.',
        'exits': {'south': 'Southern_Junction', 'north': 'Eastern_Central_Junction', 'east': 'Southern_Central_Room'},
        'items': ['Alanine'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (4, 3, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Southern_Central_Room': {
        'name': 'Southern Central Room',
        'description': 'A medium-sized room with scattered debris.',
        'exits': {'east': 'Crossroads_Chamber', 'south': 'Southern_Corridor', 'north': 'Middle_Eastern_Chamber', 'west': 'Lower_Central_Chamber'},
        'items': ['energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (5, 3, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Crossroads_Chamber': {
        'name': 'Crossroads Chamber',
        'description': 'Four passages meet here.',
        'exits': {'west': 'Southern_Central_Room', 'east': 'Eastern_Middle_Room', 'north': 'First_Crystal_Chamber', 'south': 'Southern_Bend'},
        'items': ['energy', 'energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (6, 3, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Eastern_Middle_Room': {
        'name': 'Eastern Middle Room',
        'description': 'A room in the eastern section.',
        'exits': {'south': 'Southern_Alcove', 'east': 'Eastern_Alcove', 'west': 'Crossroads_Chamber'},
        'items': ['Serine'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (7, 3, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Eastern_Alcove': {
        'name': 'Eastern Alcove',
        'description': 'A small alcove in the eastern section.',
        'exits': {'south': 'Southeast_Corner', 'west': 'Eastern_Middle_Room', 'north': 'Far_Eastern_Chamber'},
        'items': ['Threonine'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (8, 3, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Western_Gallery': {
        'name': 'Western Gallery',
        'description': 'A long gallery with ancient paintings on the walls.',
        'exits': {'south': 'Western_Wall_Room', 'north': 'Western_Tower_Room', 'east': 'Western_Middle_Hub'},
        'items': ['Isoleucine', 'energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (1, 4, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Western_Middle_Hub': {
        'name': 'Western Middle Hub',
        'description': 'A hub connecting the western areas.',
        'exits': {'south': 'Western_Hub', 'west': 'Western_Gallery', 'north': 'Northwestern_Chamber', 'east': 'Central_Hub'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (2, 4, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Central_Hub': {
        'name': 'Central Hub',
        'description': 'The heart of the labyrinth. Passages branch in all directions.',
        'exits': {'west': 'Western_Middle_Hub', 'north': 'North-Central_Hub', 'east': 'Eastern_Central_Junction'},
        'items': ['energy', 'energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (3, 4, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Eastern_Central_Junction': {
        'name': 'Eastern Central Junction',
        'description': 'A junction connecting central and eastern areas.',
        'exits': {'west': 'Central_Hub', 'north': 'Central_North_Junction', 'south': 'Lower_Central_Chamber'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (4, 4, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Middle_Eastern_Chamber': {
        'name': 'Middle Eastern Chamber',
        'description': 'A chamber with strange acoustics.',
        'exits': {'south': 'Southern_Central_Room', 'north': 'Eastern_North_Junction'},
        'items': ['Glutamine', 'Ar', 'Ar'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (5, 4, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'First_Crystal_Chamber': {
        'name': 'First Crystal Chamber',
        'description': 'A crystal barrier stands in the room. It glows faintly.',
        'exits': {'south': 'Crossroads_Chamber'},
        'items': ['Cysteine'],
        'required_state': None,
        'hidden_exits': {'east': 'Hidden_Eastern_Chamber'},
        'apparatuses': {},
        'coords': (6, 4, -1),
        'hidden_commands': [],
        'enemies': [
            CrystalEnemy('Glowing Crystal Wall', 15)
        ],
        'enemy_reward': {
            'type': 'hidden_exit',
            'value': None,
            'message': 'The glowing crystal shatters, opening a path east!'
        }
    },
    'Hidden_Eastern_Chamber': {
        'name': 'Hidden Eastern Chamber',
        'description': 'A secret chamber, previously blocked by the crystal.',
        'exits': {'west': 'First_Crystal_Chamber'},
        'items': ['Phenylalanine'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (7, 4, -1),
        'hidden_commands': [],
        'enemies': [],
        'hidden': True
    },
    'Far_Eastern_Chamber': {
        'name': 'Far Eastern Chamber',
        'description': 'The far eastern chamber.',
        'exits': {'south': 'Eastern_Alcove'},
        'items': ['energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (8, 4, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Western_Tower_Room': {
        'name': 'Western Tower Room',
        'description': 'A tall room with a high ceiling.',
        'exits': {'south': 'Western_Gallery', 'north': 'Western_Archive', 'east': 'Northwestern_Chamber'},
        'items': ['Tyrosine', 'energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (1, 5, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Northwestern_Chamber': {
        'name': 'Northwestern Chamber',
        'description': 'A quite large chamber.',
        'exits': {'south': 'Western_Middle_Hub', 'west': 'Western_Tower_Room'},
        'items': ['Asparagine', 'energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (2, 5, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'North-Central_Hub': {
        'name': 'North-Central Hub',
        'description': 'A major hub in the northern area.',
        'exits': {'south': 'Central_Hub', 'north': 'Dark_Matter_Nexus', 'east': 'Central_North_Junction'},
        'items': ['energy', 'energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (3, 5, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Central_North_Junction': {
        'name': 'Central North Junction',
        'description': 'A junction in the northern central area.',
        'exits': {'west': 'North-Central_Hub', 'south': 'Eastern_Central_Junction', 'north': 'Upper_Central_Chamber', 'east': 'Eastern_North_Junction'},
        'items': ['energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (4, 5, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Eastern_North_Junction': {
        'name': 'Eastern North Junction',
        'description': 'A junction in the northeastern area.',
        'exits': {'west': 'Central_North_Junction', 'south': 'Middle_Eastern_Chamber', 'east': 'Upper_Eastern_Chamber'},
        'items': ['Glutamate', 'energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (5, 5, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Upper_Eastern_Chamber': {
        'name': 'Upper Eastern Chamber',
        'description': 'The chamber has a strong smell to it.',
        'exits': {'west': 'Eastern_North_Junction', 'east': 'Eastern_Upper_Gallery'},
        'items': ['energy', 'Acetic-Acid', 'Acetic-Acid'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (6, 5, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Eastern_Upper_Gallery': {
        'name': 'Eastern Upper Gallery',
        'description': 'The upper section of the eastern gallery.',
        'exits': {'west': 'Upper_Eastern_Chamber', 'north': 'Northeast_Upper_Room', 'east': 'Eastern_Wall_Gallery'},
        'items': ['energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (7, 5, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Eastern_Wall_Gallery': {
        'name': 'Eastern Wall Gallery',
        'description': 'A gallery along the eastern wall.',
        'exits': {'north': 'Eastern_Upper_Terminus', 'west': 'Eastern_Upper_Gallery'},
        'items': ['Aspartate', 'energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (8, 5, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Western_Archive': {
        'name': 'Western Archive',
        'description': 'Ancient scrolls line the walls. Most have crumbled to dust.',
        'exits': {'south': 'Western_Tower_Room', 'east': 'Northwest_Upper_Chamber'},
        'items': ['Lysine', 'energy', 'energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (1, 6, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Northwest_Upper_Chamber': {
        'name': 'Northwest Upper Chamber',
        'description': 'A chamber in the nortwest.',
        'exits': {'west': 'Western_Archive', 'north': 'Far_Northwest_Chamber', 'east': 'Dark_Matter_Nexus'},
        'items': ['Arginine', 'energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (2, 6, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Dark_Matter_Nexus': {
        'name': 'Dark Matter Nexus',
        'description': 'An oppressive darkness fills this chamber. Dark matter swirls menacingly.',
        'exits': {'south': 'North-Central_Hub', 'west': 'Northwest_Upper_Chamber', 'east': 'Upper_Central_Chamber'},
        'items': ['energy', 'energy', 'energy', 'energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (3, 6, -1),
        'hidden_commands': [],
        'enemies': [
            DarkMatterEnemy('Dark Matter Beast', 35)
        ],
        'enemy_reward': {
            'type': 'molecule',
            'value': 'HCl',
            'message': 'The beast dissipates, revealing hydrochloric acid!'
        }
    },
    'Upper_Central_Chamber': {
        'name': 'Upper Central Chamber',
        'description': 'The walls give way to a chamber.',
        'exits': {'south': 'Central_North_Junction', 'west': 'Dark_Matter_Nexus', 'north': 'Northern_Central_Chamber', 'east': 'Second_Crystal_Barrier'},
        'items': ['energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (4, 6, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Second_Crystal_Barrier': {
        'name': 'Second Crystal Barrier',
        'description': 'A massive crystal blocks the passage.',
        'exits': {'west': 'Upper_Central_Chamber'},
        'items': ['energy', 'energy'],
        'required_state': None,
        'hidden_exits': {'east': 'Hidden_Northeast_Chamber'},
        'apparatuses': {},
        'coords': (5, 6, -1),
        'hidden_commands': [],
        'enemies': [
            CrystalEnemy('Pulsing Crystal Barrier', 18)
        ],
        'enemy_reward': {
            'type': 'hidden_exit',
            'value': None,
            'message': 'The crystal explodes, revealing a hidden room'
        }
    },
    'Hidden_Northeast_Chamber': {
        'name': 'Hidden Northeast Chamber',
        'description': 'A chamber hidden behind the crystal.',
        'exits': {'west': 'Second_Crystal_Barrier'},
        'items': ['Histidine', 'energy', 'energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (6, 6, -1),
        'hidden_commands': [],
        'enemies': [],
        'hidden': True
    },
    'Northeast_Upper_Room': {
        'name': 'Northeast Upper Room',
        'description': 'A room in the northeast upper area.',
        'exits': {'south': 'Eastern_Upper_Gallery', 'east': 'Eastern_Upper_Terminus'},
        'items': ['energy', 'Na2CO3'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (7, 6, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Eastern_Upper_Terminus': {
        'name': 'Eastern Upper Terminus',
        'description': 'The passage ends at the eastern wall.',
        'exits': {'south': 'Eastern_Wall_Gallery', 'north': 'Northeast_Approach', 'west': 'Northeast_Upper_Room'},
        'items': ['energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (8, 6, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Western_Observatory': {
        'name': 'Western Observatory',
        'description': 'A room with a domed ceiling and astronomical charts.',
        'exits': {'north': 'Labyrinth_Exit', 'east': 'Far_Northwest_Chamber'},
        'items': ['energy', 'energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (1, 7, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Far_Northwest_Chamber': {
        'name': 'Far Northwest Chamber',
        'description': 'A chamber in the northwestern section.',
        'exits': {'south': 'Northwest_Upper_Chamber', 'west': 'Western_Observatory', 'east': 'Northern_Approach_West'},
        'items': ['energy', 'Na2CO3'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (2, 7, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Northern_Approach_West': {
        'name': 'Northern Approach West',
        'description': 'A tunnel approaching the northern reaches.',
        'exits': {'west': 'Far_Northwest_Chamber', 'east': 'Northern_Central_Chamber'},
        'items': ['energy', 'energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (3, 7, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Northern_Central_Chamber': {
        'name': 'Northern Central Chamber',
        'description': 'A small chamber in the northern section.',
        'exits': {'south': 'Upper_Central_Chamber', 'west': 'Northern_Approach_West', 'north': 'Final_Approach_West', 'east': 'Northern_Approach_East'},
        'items': ['energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (4, 7, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Northern_Approach_East': {
        'name': 'Northern Approach East',
        'description': 'The approach to the east.',
        'exits': {'west': 'Northern_Central_Chamber', 'north': 'Upper_Dark_Chamber', 'east': 'Far_Northern_East_Chamber'},
        'items': ['energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (5, 7, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Far_Northern_East_Chamber': {
        'name': 'Far Northern East Chamber',
        'description': 'A chamber in the northeastern area.',
        'exits': {'west': 'Northern_Approach_East', 'north': 'Final_Crystal_Guardian'},
        'items': ['energy'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (6, 7, -1),
        'hidden_commands': [],
        'enemies': []
        },
    'Northeast_Approach': {
	    'name': 'Northeast Approach',
	    'description': 'The northeastern approach to the final section.',
        'exits': {'south': 'Eastern_Upper_Terminus', 'west': 'Northeast_Junction', 'north': 'Northern_Wall_East'},
	    'items': ['energy', 'Acetic-Acid', 'Acetic-Acid'],
	    'required_state': None,
	    'hidden_exits': {},
	    'apparatuses': {},
	    'coords': (8, 7, -1),
	    'hidden_commands': [],
	    'enemies': []
	    },
    'Northeast_Junction': {
	    'name': 'Northeast Junction',
	    'description': 'A junction in the northeast.',
	    'exits': {'east': 'Northeast_Approach'},
	    'items': ['energy'],
	    'required_state': None,
	    'hidden_exits': {},
	    'apparatuses': {},
	    'coords': (7, 7, -1),
	    'hidden_commands': [],
	    'enemies': []
	    },
    'Labyrinth_Exit': {
	    'name': 'Labyrinth Exit',
	    'description': 'The ending of the labyrinth. The ceiling opens in a pitch black hole.',
        'exits': {'south': 'Western_Observatory', 'east': 'Northern_Wall_West', 'up': 'Pitch_Black_Cavern'},
	    'items': ['energy', 'energy', 'energy'],
	    'required_state': None,
	    'hidden_exits': {},
	    'apparatuses': {},
	    'coords': (1, 8, -1),
	    'hidden_commands': [],
	    'enemies': []
	    },
    'Northern_Wall_West': {
	    'name': 'Northern Wall West',
	    'description': 'A room along the northern wall.',
	    'exits': {'west': 'Labyrinth_Exit', 'east': 'Northern_Wall_Room_A'},
	    'items': ['energy'],
	    'required_state': None,
	    'hidden_exits': {},
	    'apparatuses': {},
	    'coords': (2, 8, -1),
	    'hidden_commands': [],
	    'enemies': []
	    },
    'Northern_Wall_Room_A': {
	    'name': 'Northern Wall Room A',
	    'description': 'A room adjacent to the northern wall.',
	    'exits': {'west': 'Northern_Wall_West', 'east': 'Final_Approach_West'},
	    'items': ['Na2CO3', 'Na2CO3'],
	    'required_state': None,
	    'hidden_exits': {},
	    'apparatuses': {},
	    'coords': (3, 8, -1),
	    'hidden_commands': [],
	    'enemies': []
	    },
    'Final_Approach_West': {
	    'name': 'Final Approach West',
	    'description': 'You are approaching the final chambers.',
	    'exits': {'south': 'Northern_Central_Chamber', 'west': 'Northern_Wall_Room_A'},
	    'items': ['energy', 'energy'],
	    'required_state': None,
	    'hidden_exits': {},
	    'apparatuses': {},
	    'coords': (4, 8, -1),
	    'hidden_commands': [],
	    'enemies': []
	    },
    'Upper_Dark_Chamber': {
	    'name': 'Upper Dark Chamber',
	    'description': 'Dark matter coalesces here, forming a menacing shape.',
	    'exits': {'south': 'Northern_Approach_East', 'east': 'Final_Crystal_Guardian'},
	    'items': ['energy', 'energy', 'energy', 'energy'],
	    'required_state': None,
	    'hidden_exits': {},
	    'apparatuses': {},
	    'coords': (5, 8, -1),
	    'hidden_commands': [],
	    'enemies': [
		    DarkMatterEnemy('Dark Matter Sentinel', 45)
	    ],
	    'enemy_reward': {
		    'type': 'molecule',
		    'value': 'HNO3',
		    'message': 'The sentinel vanishes, leaving behind nitric acid!'
		    }
	    },
    'Final_Crystal_Guardian': {
	    'name': 'Final Crystal Guardian',
	    'description': 'A crystal barrier guards the path',
        'exits': {'west': 'Upper_Dark_Chamber', 'south': 'Far_Northern_East_Chamber', 'east': 'Northern_Wall_Room_B'},
	    'items': ['energy', 'energy'],
	    'required_state': None,
	    'hidden_exits': {},
	    'apparatuses': {},
	    'coords': (6, 8, -1),
	    'hidden_commands': [],
	    'enemies': [
		    CrystalEnemy('Magnificent Crystal Guardian', 25)
	    ],
	    'enemy_reward': {
		    'type': 'molecule',
		    'value': 'Cl2',
		    'message': 'The guardian crystal shatters magnificently, leaving behind a potent molecule.'
		    }
	    },
    'Northern_Wall_Room_B': {
	    'name': 'Northern Wall Room B',
	    'description': 'A room along the northern wall.',
	    'exits': {'west': 'Final_Crystal_Guardian'},
	    'items': ['N2', 'N2'],
	    'required_state': None,
	    'hidden_exits': {},
	    'apparatuses': {},
	    'coords': (7, 8, -1),
	    'hidden_commands': [],
	    'enemies': []
	    },
    'Northern_Wall_East': {
	    'name': 'Northern Wall East',
	    'description': 'The northern wall continues.',
        'exits': {'south': 'Northeast_Approach'},
	    'items': ['energy', 'F2'],
	    'required_state': None,
	    'hidden_exits': {},
	    'apparatuses': {},
	    'coords': (8, 8, -1),
	    'hidden_commands': [],
	    'enemies': []
	    },

##############
# CHAPTER VI #
##############

    'Pitch_Black_Cavern': {
        'name': 'Pitch Black Cavern',
        'description': 'You have never observed such dark darkness. Dark presences linger all around this area. Your final quest will be to find phosphatidylcholine.',
        'exits': {'west': 'Narrow_Winding_Path', 'down': 'Labyrinth_Exit'},
        'items': ['Pb', 'Pb'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (1, 8, 0),
        'hidden_commands': [],
        'enemies': []
    },
    'Dark_Pond': {
        'name': 'Dark Pond',
        'description': 'A dark, still pond. Strange energies swirl beneath the surface.',
        'exits': {'east': 'Narrow_Winding_Path', 'south': 'Dark_Shore'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-1, 8, 0),
        'hidden_commands': [],
        'enemies': []
    },
    'Narrow_Winding_Path': {
        'name': 'Narrow Winding Path',
        'description': 'A narrow path winds between two dark areas. The air is thick and oppressive.',
        'exits': {'west': 'Dark_Pond', 'east': 'Pitch_Black_Cavern'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (0, 8, 0),
        'hidden_commands': [],
        'enemies': []
    },
    'Dark_Shore': {
        'name': 'Dark Shore',
        'description': 'The shore of the pond. Fading dark matter drifts here, weakened but still dangerous.',
        'exits': {'north': 'Dark_Pond', 'down': 'Winding_Stairs'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-1, 7, 0),
        'hidden_commands': [],
        'enemies': [
            DarkMatterEnemy('Fading Dark Matter Wisp', 10)
        ],
        'enemy_reward': {
            'type': 'molecule',
            'value': 'HCl',
            'message': 'The fading wisp dissolves, leaving behind hydrochloric acid!'
        }
    },
    'Winding_Stairs': {
        'name': 'Winding Stairs',
        'description': 'Stone stairs wind downward into darkness. The walls are damp and cold.',
        'exits': {'up': 'Dark_Shore', 'south': 'Dark_Path1'},
        'items': ['energy', 'energy', 'O2', 'O2'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-1, 7, -1),
        'hidden_commands': [],
        'enemies': [
            DarkMatterEnemy('Dark Matter Wisp', 15)
        ],
        'enemy_reward': {
            'type': 'molecule',
            'value': 'C',
            'message': 'The wisp fades, revealing a carbon atom!'
        }
    },
    'Dark_Path1': {
        'name': 'Dark Path',
        'description': 'A dark passage carved through stone. Multiple paths branch from here.',
        'exits': {'north': 'Winding_Stairs', 'west': 'Cavern_II', 'east': 'Cavern_I', 'south': 'Dark_Path2'},
        'items': ['HCl'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-1, 6, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Cavern_I': {
        'name': 'Cavern I',
        'description': 'A small cavern.',
        'exits': {'west': 'Dark_Path1'},
        'items': ['HCl'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (0, 6, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Cavern_II': {
        'name': 'Cavern II',
        'description': 'A larger cavern. An advanced enhancement apparatus stands against the far wall.',
        'exits': {'east': 'Dark_Path1'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {
            'Advanced_Damage_Enhancer': {
                'name': 'Advanced Damage Enhancer',
                'description': 'A more powerful apparatus that significantly enhances combat capabilities.',
                'requires': 'Au',
                'produces': ['enhancement_token'],
                'enhancement_type': 'damage',
                'min_damage_boost': 1,
                'max_damage_boost': 4,
                'gold_required': 5,
                'gold_inserted': 0,
                'contents': None
            }
        },
        'coords': (-2, 6, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Dark_Path2': {
        'name': 'Dark Path',
        'description': 'The dark passage continues deeper into the caverns.',
        'exits': {'north': 'Dark_Path1', 'south': 'Dark_Path3'},
        'items': ['Acetic-Acid', 'Acetic-Acid', 'Acetic-Acid', 'Acetic-Acid'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-1, 5, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Dark_Path3': {
        'name': 'Dark Path',
        'description': 'Dark matter coalesces here, forming a threatening presence.',
        'exits': {'north': 'Dark_Path2', 'south': 'Crystal_Chamber'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-1, 4, -1),
        'hidden_commands': [],
        'enemies': [
            DarkMatterEnemy('Dark Matter Sentinel', 40)
        ],
        'enemy_reward': {
            'type': 'molecule',
            'value': 'CaF2',
            'message': 'The sentinel vanishes, leaving behind calcium fluoride!'
        }
    },
    'Cavern_III': {
        'name': 'Cavern III',
        'description': 'A cavern filled with acid deposits. Mercury pools on the ground. An apparatus processes materials here.',
        'exits': {'west': 'Crystal_Chamber'},
        'items': ['HCl', 'H2SO4', 'H2SO4', 'Hg'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {
            'Precious_Metal_Recycler': {
                'name': 'Precious Metal Recycler',
                'description': 'An advanced apparatus that transmutes silicon into gold through complex processes.',
                'requires': 'Si',
                'produces': 'Au',
                'contents': None
            }
        },
        'coords': (0, 3, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Crystal_Chamber': {
        'name': 'Crystal Chamber',
        'description': 'A chamber with crystalline formations on all sides. A powerful dark matter sentinel guards silicon deposits.',
        'exits': {'south': 'Dead_End', 'north': 'Dark_Path3', 'east': 'Cavern_III', 'west': 'Cavern_IV'},
        'items': ['Si'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-1, 3, -1),
        'hidden_commands': [],
        'enemies': [
            DarkMatterEnemy('Dark Matter Sentinel', 44)
        ],
        'enemy_reward': {
            'type': 'molecule',
            'value': 'Si',
            'message': 'The sentinel collapses, revealing additional silicon!'
        }
    },
    'Cavern_IV': {
        'name': 'Cavern IV',
        'description': 'A small cavern with acid deposits. An unusual vessel sits in the corner.',
        'exits': {'east': 'Crystal_Chamber'},
        'items': ['HCl', 'HCl'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {
            'Acid_Vessel': {
                'name': 'Acid Vessel',
                'description': 'A vessel that dissolves lead to produce nitric acid.',
                'requires': 'Pb',
                'produces': 'HNO3',
                'contents': None
            }
        },
        'coords': (-2, 3, -1),
        'hidden_commands': [],
        'enemies': []
    },
    'Dead_End': {
        'name': 'Dead End',
        'description': 'The path ends at a massive dark crystal barrier. You shiver from its malevolent energy.',
        'exits': {'north': 'Crystal_Chamber'},
        'items': [],
        'required_state': None,
        'hidden_exits': {'up': 'Dark_Realm'},
        'apparatuses': {},
        'coords': (-1, 2, -1),
        'hidden_commands': [],
        'enemies': [
            CrystalEnemy('Dark Crystal Barrier', 60)
        ],
        'enemy_reward': {
            'type': 'hidden_exit',
            'value': None,
            'message': 'The dark crystal shatters spectacularly! A passage upward is revealed!'
        }
    },
    'Dark_Realm': {
        'name': 'Dark Realm',
        'description': 'You enter a large and dark realm. In the middle of the room lurks the darkest being of all space-time, the leader of the army of dark...the dark matter Titan!',
        'exits': {'down': 'Dead_End'},
        'items': [],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-1, 2, 0),
        'hidden_commands': [],
        'enemies': [
            DarkMatterEnemy('Dark Matter Titan', 115)
        ],
        'enemy_reward': {
            'type': 'molecule',
            'value': 'POPC',
            'message': '\nVICTORY! You have defeated the Titan of dark matter themself. You have fought back the oppressive dark army. As you look around the darkness slowly starts to fade. You observe a molecule where the Titan has been before.'
        }
    },
}

# Win condition - molecules required to create life
REQUIRED_MOLECULES = {
    'H₂O',
    'C₆H₁₂O₆',
    'Chlorophyll-a',
    'Heme',
    'Deoxyribose',
    'Guanine',
    'Adenine',
    'Cytosine',
    'Thymine',
    'ATP',
    'Urea',
    'Glycine',
    'Valine',
    'Leucine',
    'Isoleucine',
    'Alanine',
    'Phenylalanine',
    'Tryptophan',
    'Threonine',
    'Cysteine',
    'Methionine',
    'Proline',
    'Serine',
    'Aspartate',
    'Glutamate',
    'Glutamine',
    'Asparagine',
    'Arginine',
    'Tyrosine',
    'Histidine',
    'Lysine',
    'POPC'
}

JUST_FOR_FUN = {
    'Tl',
    'HF',
    'Chromiumacetate',
    'KrF₂',
    'O₃'
}

ACHIEVEMENTS = {
    'first_collection': {'name': '🎯 First Steps', 'desc': 'Collect your first key molecule', 'unlocked': False},
    'water_created': {'name': '💧 Aqua Vita', 'desc': 'Create water from hydrogen and oxygen', 'unlocked': False},
    'first_fusion': {'name': '⚛️ Fusion Master', 'desc': 'Perform your first nuclear fusion', 'unlocked': False},
    'first_boss': {'name': '⚔️ Dark Slayer', 'desc': 'Defeat your first major enemy', 'unlocked': False},
    'ten_molecules': {'name': '🔬 Molecule Collector', 'desc': 'Collect 10 key molecules', 'unlocked': False},
    'all_amino_acids': {'name': '🧬 Protein Builder', 'desc': 'Collect all 20 amino acids', 'unlocked': False},
    'all_bases': {'name': '🧬 DNA Architect', 'desc': 'Collect all DNA bases', 'unlocked': False},
    'explorer': {'name': '🗺️ Explorer', 'desc': 'Visit 50 locations', 'unlocked': False},
    'energy_master': {'name': '⚡ Energy Master', 'desc': 'Accumulate 50 energy at once', 'unlocked': False},
    'silicon_collector': {'name': '💎 Code Breaker', 'desc': 'Collect 5 silicon atoms', 'unlocked': False},
    'python_programmer': {'name': '🐍 Python Programmer', 'desc': 'Unlock all python commands', 'unlocked': False},
    'secret_searcher': {'name': '❓ Secret Searcher', 'desc': 'Find all secret molecules', 'unlocked': False},
}

def check_achievements(player, context=''):
    """Check and unlock achievements"""
    new_achievements = []
    
    # First collection
    if not ACHIEVEMENTS['first_collection']['unlocked']:
        if len(player.collected_molecules) >= 1:
            ACHIEVEMENTS['first_collection']['unlocked'] = True
            new_achievements.append('first_collection')
    
    # Water created 
    if not ACHIEVEMENTS['water_created']['unlocked']:
        if 'H₂O' in player.collected_molecules:
            ACHIEVEMENTS['water_created']['unlocked'] = True
            new_achievements.append('water_created')
    
    # First fusion 
    if not ACHIEVEMENTS['first_fusion']['unlocked']:
        if context == 'fusion':
            ACHIEVEMENTS['first_fusion']['unlocked'] = True
            new_achievements.append('first_fusion')
    
    # First boss (enemy with 30+ HP)
    if not ACHIEVEMENTS['first_boss']['unlocked']:
        if context == 'boss_defeated':
            ACHIEVEMENTS['first_boss']['unlocked'] = True
            new_achievements.append('first_boss')
    
    # Ten molecules
    if not ACHIEVEMENTS['ten_molecules']['unlocked']:
        if len(player.collected_molecules & REQUIRED_MOLECULES) >= 10:
            ACHIEVEMENTS['ten_molecules']['unlocked'] = True
            new_achievements.append('ten_molecules')
    
    # All amino acids
    if not ACHIEVEMENTS['all_amino_acids']['unlocked']:
        amino_acids = {'Glycine', 'Alanine', 'Valine', 'Leucine', 'Isoleucine', 'Proline',
                       'Phenylalanine', 'Tryptophan', 'Tyrosine', 'Serine', 'Threonine',
                       'Cysteine', 'Methionine', 'Asparagine', 'Glutamine', 'Aspartate',
                       'Glutamate', 'Lysine', 'Arginine', 'Histidine'}
        if amino_acids.issubset(player.collected_molecules):
            ACHIEVEMENTS['all_amino_acids']['unlocked'] = True
            new_achievements.append('all_amino_acids')
    
    # All DNA bases
    if not ACHIEVEMENTS['all_bases']['unlocked']:
        dna_bases = {'Adenine', 'Guanine', 'Cytosine', 'Thymine'}
        if dna_bases.issubset(player.collected_molecules):
            ACHIEVEMENTS['all_bases']['unlocked'] = True
            new_achievements.append('all_bases')
    
    # Explorer
    if not ACHIEVEMENTS['explorer']['unlocked']:
        if len(player.visited_locations) >= 50:
            ACHIEVEMENTS['explorer']['unlocked'] = True
            new_achievements.append('explorer')
    
    # Energy master
    if not ACHIEVEMENTS['energy_master']['unlocked']:
        if player.energy >= 50:
            ACHIEVEMENTS['energy_master']['unlocked'] = True
            new_achievements.append('energy_master')
    
    # Silicon collector
    if not ACHIEVEMENTS['silicon_collector']['unlocked']:
        if player.silicon_atoms >= 5:
            ACHIEVEMENTS['silicon_collector']['unlocked'] = True
            new_achievements.append('silicon_collector')

    # Secret searcher
    if not ACHIEVEMENTS['secret_searcher']['unlocked']:
        if len(player.optional_molecules) == len(JUST_FOR_FUN):
            ACHIEVEMENTS['secret_searcher']['unlocked'] = True
            new_achievements.append('secret_searcher')

    # Python programmer
    if not ACHIEVEMENTS['python_programmer']['unlocked']:
        if len(player.discovered_commands) == len(PYTHON_COMMANDS):
            ACHIEVEMENTS['python_programmer']['unlocked'] = True
            new_achievements.append('python_programmer')

    # Display new
    for achievement_key in new_achievements:
        achievement = ACHIEVEMENTS[achievement_key]
        print("\n" + "=" * 40)
        print(f"🏆 ACHIEVEMENT UNLOCKED! 🏆")
        print(f"{achievement['name']}")
        print(f"{achievement['desc']}")
        print("=" * 40)
        time.sleep(1.5)

# Define available Python Commands
PYTHON_COMMANDS = {
    'python.teleport': {
        'cost': 3,
        'description': 'Teleport to any location',
        'syntax': 'python.teleport(location: str)',
        'hidden': True,
        'teaching': 'Function calls with string parameters'
    },
    'python.spawn': {
        'cost': 7,
        'description': 'Spawn any molecule',
        'syntax': 'python.spawn(molecule: str)',
        'hidden': True,
        'teaching': 'Function calls and object creation'
    },
    'python.energy': {
        'cost': 5,
        'description': 'Add energy (max. 15)',
        'syntax': 'python.energy(amount: int)',
        'hidden': True,
        'teaching': 'Function calls with integer parameters'
    },
    'python.len': {
        'cost': 0,
        'description': 'Count inventory items',
        'syntax': 'python.len(inventory)',
        'hidden': True,
        'teaching': 'The len() function for collections'
    },
    'python.list': {
        'cost': 2,
        'description': 'List all molecules',
        'syntax': 'python.list(MOLECULES)',
        'hidden': True,
        'teaching': 'Working with dictionaries and lists'
    },
}

def show_python_help(player):
    """Show available Python commands"""
    print(f"\n" + "═" * 70)
    print(f"🐍 PYTHON COMMAND INTERFACE")
    print(f"═" * 70)
    print(f"💎 Silicon atoms available: {player.silicon_atoms}")
    if player.silicon_atoms == 0:
        print(f"⚠️  You need silicon atoms to execute commands!")
        print(f"💡 Collect 'Si' items to gain silicon atoms")
    print(f"\n📝 Each command costs silicon atoms to execute.")
    print(f"   Type the command exactly as shown to use it.\n")

    # Show discovered commands
    discovered_cmds = [cmd for cmd in PYTHON_COMMANDS.keys() 
                      if not PYTHON_COMMANDS[cmd]['hidden'] or cmd in player.discovered_commands]
    
    if discovered_cmds:
        print(f"✅ AVAILABLE COMMANDS:\n")
        for cmd_name in discovered_cmds:
            cmd_data = PYTHON_COMMANDS[cmd_name]
            discovered_mark = " 🔓" if cmd_name in player.discovered_commands else ""
            cost_color = "💎" if cmd_data['cost'] > 0 else "🆓"
            
            print(f"  {cost_color} {cmd_name}{discovered_mark}")
            print(f"     Cost: {cmd_data['cost']} atom(s)")
            print(f"     {cmd_data['description']}")
            print(f"     Syntax: {cmd_data['syntax']}")
            print()
    
    hidden_count = sum(1 for cmd_name, cmd_data in PYTHON_COMMANDS.items()
                      if cmd_data['hidden'] and cmd_name not in player.discovered_commands)
    
    if hidden_count > 0:
        print(f"  🔒 {hidden_count} hidden command(s) remain to be discovered...")
        print(f"  💡 Use 'examine' in rooms to search for Python notes")

    print(f"\n" + "═" * 70)

def execute_python_command(player, command_line):
    """Execute a Python-style command"""
    # Parse the command
    command_line = command_line.strip()
    
    # Check if it's a valid Python command
    cmd_name = None
    for name in PYTHON_COMMANDS.keys():
        if command_line.startswith(name):
            cmd_name = name
            break
    
    if not cmd_name:
        print(f"\n❌ Unknown Python command. Type 'python.help()' for available commands.")
        return
    
    cmd_data = PYTHON_COMMANDS[cmd_name]
    
    # Check if command is discovered (or not hidden)
    if cmd_data['hidden'] and cmd_name not in player.discovered_commands:
        print(f"\n❌ Command not yet discovered!")
        return
    
    # Check silicon atoms
    if player.silicon_atoms < cmd_data['cost']:
        print(f"\n❌ Insufficient silicon atoms! Need {cmd_data['cost']}, have {player.silicon_atoms}")
        return
    
    # Execute the command
    try:
        # python.teleport("location")
        if cmd_name == 'python.teleport':
            import re
            match = re.search(r'python\.teleport\(["\'](.+?)["\']\)', command_line)
            if match:
                location = match.group(1)
                if location in WORLD:
                    player.silicon_atoms -= cmd_data['cost']
                    player.location = location
                    player.visited_locations.add(location)
                    print(f"\n🐍 >>> Executing: {command_line}")
                    print(f"✨ Teleported to {WORLD[location]['name']}!")
                    show_location(player)
                else:
                    print(f"\n❌ Location '{location}' not found.")
            else:
                print(f"\n❌ Syntax error! Expected: python.teleport(\"location_name\")")
        
        # python.spawn("molecule")
        elif cmd_name == 'python.spawn':
            import re
            match = re.search(r'python\.spawn\(["\'](.+?)["\']\)', command_line)
            if match:
                molecule_key = match.group(1)
                if molecule_key in MOLECULES:
                    player.silicon_atoms -= cmd_data['cost']
                    molecule = MOLECULES[molecule_key]
                    print(f"\n🐍 >>> Executing: {command_line}")
                    
                    # Check if radioactive
                    if 'radioactive' in molecule.properties:
                        radioactive_item = RadioactiveItem(molecule, player.next_item_id, player)
                        player.next_item_id += 1
                        radioactive_item.start_decay_timer()
                        player.inventory.append(radioactive_item)
                        player.decay_timers[radioactive_item.item_id] = radioactive_item
                        print(f"✨ Spawned {molecule.name} ({molecule.symbol}) ☢️")
                    else:
                        player.add_to_inventory(molecule)
                else:
                    print(f"\n❌ Molecule '{molecule_key}' not found.")
                    print(f"   Hint: Use python.list(MOLECULES) to see valid molecules.")
            else:
                print(f"\n❌ Syntax error! Expected: python.spawn(\"molecule_key\")")
        
        # python.energy(amount)
        elif cmd_name == 'python.energy':
            import re
            match = re.search(r'python\.energy\((\d+)\)', command_line)
            if match:
                amount = int(match.group(1))
                if amount <= 15:
                    player.silicon_atoms -= cmd_data['cost']
                    player.energy += amount
                    print(f"\n🐍 >>> Executing: {command_line}")
                    print(f"✨ Added {amount} energy! Total: {player.energy}")
                else:
                    print(f"\n❌ ERROR! You tried to add too much energy") 
            else:
                print(f"\n❌ Syntax error! Expected: python.energy(number)")
        
        # python.len(inventory)
        elif cmd_name == 'python.len':
            if 'inventory' in command_line:
                player.silicon_atoms -= cmd_data['cost']
                print(f"\n🐍 >>> Executing: {command_line}")
                print(f">>> {len(player.inventory)}")
                print(f"   (You have {len(player.inventory)} item(s) in inventory)")
            else:
                print(f"\n❌ Syntax error! Expected: python.len(inventory)")
        
        # python.list(MOLECULES) - hidden command
        elif cmd_name == 'python.list':
            if 'MOLECULES' in command_line:
                player.silicon_atoms -= cmd_data['cost']
                print(f"\n🐍 >>> Executing: {command_line}")
                print(f"📋 Available molecules:")
                for key in sorted(MOLECULES.keys()):
                    mol = MOLECULES[key]
                    print(f"   '{key}' - {mol.name} ({mol.symbol})")
            else:
                print(f"\n❌ Syntax error! Expected: python.list(MOLECULES)")
    
    except Exception as e:
        print(f"\n❌ Runtime error: {e}")

def discover_python_command(player, command_name):
    """Discover a hidden Python command"""
    if command_name in PYTHON_COMMANDS and PYTHON_COMMANDS[command_name]['hidden']:
        if command_name not in player.discovered_commands:
            player.discovered_commands.add(command_name)
            print(f"\n🔓 NEW PYTHON COMMAND DISCOVERED: {command_name}")
            print(f"   {PYTHON_COMMANDS[command_name]['description']}")
            print(f"   Type 'python.help()' to see details.")
            PYTHON_COMMANDS[command_name]['hidden'] = False
            return True
    return False

def examine_room(player):
    """Examine the current room for hidden commands"""
    loc = WORLD[player.location]
    
    if 'hidden_commands' in loc and loc['hidden_commands']:
        print(f"\n🔍 You examine {loc['name']} carefully...")
        print(f"\n📜 You find a note with Python code scribbled on it:")
        
        for cmd in loc['hidden_commands']:
            if cmd in PYTHON_COMMANDS:
                print(f"\n   # {PYTHON_COMMANDS[cmd]['teaching']}")
                print(f"   {PYTHON_COMMANDS[cmd]['syntax']}")
                discover_python_command(player, cmd)
        
        # Remove after discovery
        loc['hidden_commands'] = []
    else:
        print(f"\n🔍 You examine {loc['name']} but find nothing special.")

def clear_screen():
    os.system('cls' if os.name == 'nt' else 'clear')

def slow_print(text, delay=0.03):
    """Print text with a typewriter effect"""
    for char in text:
        sys.stdout.write(char)
        sys.stdout.flush()
        time.sleep(delay)
    print()


def format_text(text, max_width=70, preserve_indent=True):
    """
    Automatically format text to fit within max_width, inserting line breaks.
    Preserves manual line breaks and optionally preserves indentation.
    """
    import textwrap

    # Split by manual line breaks first
    paragraphs = text.split('\n')
    formatted_lines = []

    for paragraph in paragraphs:
        if not paragraph.strip():
            # Preserve empty lines
            formatted_lines.append('')
        else:
            if preserve_indent:
                # Detect the indentation of the first line
                indent_match = len(paragraph) - len(paragraph.lstrip())
                indent = paragraph[:indent_match]

                # Wrap the paragraph with subsequent indent
                wrapped = textwrap.fill(
                    paragraph,
                    width=max_width,
                    break_long_words=False,
                    break_on_hyphens=False,
                    subsequent_indent=indent  # This preserves indent on wrapped lines
                )
            else:
                # Wrap without preserving indent
                wrapped = textwrap.fill(
                    paragraph,
                    width=max_width,
                    break_long_words=False,
                    break_on_hyphens=False
                )
            formatted_lines.append(wrapped)

    return '\n'.join(formatted_lines)

def print_formatted(text, max_width=70):
    """Print text with automatic formatting"""
    print(format_text(text, max_width))

def list_enemies(player):
    """List all enemies in current location"""
    loc = WORLD[player.location]
    enemies = loc.get('enemies', [])
    active_enemies = [e for e in enemies if not e.defeated]
    
    if not active_enemies:
        print(f"\n✓ No enemies here.")
        return []
    
    print(f"\n⚔️  ENEMIES:")
    for i, enemy in enumerate(active_enemies, 1):
        if isinstance(enemy, AntimatterEnemy):
            print(f"  {i}. {enemy.name} ({enemy.symbol})")
            print(f"     Type: Antimatter - Requires {enemy.required_matter} to defeat")
        elif isinstance(enemy, DarkMatterEnemy):
            print(f"  {i}. {enemy.name}")
            print(f"     Type: Dark Matter - {enemy.get_hp_bar()}")
        elif isinstance(enemy, CrystalEnemy):
            print(f"  {i}. {enemy.name}")
            print(f"     Type: Crystal - {enemy.get_status()}")
            if enemy.vulnerable_to == 'acids':
                print(f"     Weakness: Acidic substances")
            else:
                print(f"     Weakness: Unknown (requires specific molecule)")
    
    return active_enemies

def fight_antimatter(player, enemy_index):
    """Fight an antimatter enemy"""
    loc = WORLD[player.location]
    enemies = loc.get('enemies', [])
    active_enemies = [e for e in enemies if not e.defeated]
    
    if enemy_index < 1 or enemy_index > len(active_enemies):
        print(f"\n❌ Invalid enemy number!")
        return
    
    enemy = active_enemies[enemy_index - 1]
    
    if not isinstance(enemy, AntimatterEnemy):
        print(f"\n❌ That's not an antimatter enemy! Use 'attack' for dark matter.")
        return
    
    print(f"\n⚔️  Engaging {enemy.name}!")
    print(f"   Required: {enemy.required_matter}")
    
    # Check if player has the required matter in inventory
    has_matter = False
    matter_item = None
    matter_index = None
    
    for i, item in enumerate(player.inventory):
        item_symbol = item.molecule.symbol if hasattr(item, 'molecule') else item.symbol
        if item_symbol == enemy.required_matter:
            has_matter = True
            matter_item = item
            matter_index = i
            break
    
    if not has_matter:
        print(f"\n❌ You don't have {enemy.required_matter} to annihilate this antimatter!")
        print(f"   You need the corresponding matter particle.")
        return
    
    # Perform annihilation
    clear_screen()
    print(f"\n💥 ANNIHILATION!")
    print(f"   {enemy.required_matter} + {enemy.symbol} → Energy!")
    
    # Remove matter from inventory
    player.inventory.pop(matter_index)
    
    # Add energy from annihilation (E=mc²!)
    energy_released = 10  # Antimatter annihilation releases huge energy
    player.energy += energy_released
    print(f"   Released {energy_released} energy from matter-antimatter annihilation!")
    
    # Defeat enemy
    enemy.defeated = True
    print(f"   {enemy.name} has been annihilated!")

    check_and_grant_enemy_reward(player)
    #show_location(player)

def attack_dark_matter(player, enemy_index):
    """Attack a dark matter enemy with energy"""
    import random
    
    loc = WORLD[player.location]
    enemies = loc.get('enemies', [])
    active_enemies = [e for e in enemies if not e.defeated]
    
    if enemy_index < 1 or enemy_index > len(active_enemies):
        print(f"\n❌ Invalid enemy number! Use 'enemies' to see a list of present enemies.")
        return
    
    enemy = active_enemies[enemy_index - 1]
    
    if not isinstance(enemy, DarkMatterEnemy):
        if isinstance(enemy, AntimatterEnemy):
            print(f"\n❌ That's an antimatter enemy! Use 'annihilate' instead.")
            return
        elif isinstance(enemy, CrystalEnemy):
            print(f"\n❌ That's a crystal enemy! Use 'dissolve' instead.")
            return

    if player.energy < 1:
        print(f"\n❌ Not enough energy!")
        print(f"💡 Tip: Collect energy or perform energy-producing reactions")
        return
    
    # Use 1 energy to attack
    clear_screen()
    player.energy -= 1
    
    # Roll for damage 
    damage = player.get_damage(player.min_damage, player.max_damage)
    
    print("\n" + "=" * 35)
    print(f"⚡ You channel energy at {enemy.name}!")
    print(f"🎲 You roll... ", end="", flush=True)
    time.sleep(0.5)
    if damage >= player.max_damage * 0.8:
        print(f"💥 CRITICAL HIT! {damage} damage!")
    elif damage <= player.min_damage + 1:
        print(f"💫 Glancing blow... {damage} damage")
    else:
        print(f"⚔️  {damage} damage!")

    defeated = enemy.take_damage(damage)
    
    if defeated:
        print(f"\n💀 {enemy.name} dissipates into nothingness!")
        check_and_grant_enemy_reward(player)
        if player.location not in player.rooms_cleared:
            show_location(player)
            time.sleep(1)
        else:
            return
    else:
        print(f"   {enemy.get_hp_bar()}")
        remaining_hp_percent = (enemy.current_hp / enemy.max_hp) * 100
        if remaining_hp_percent <= 25:
            print(f"⚔️  The dark matter is weakening... Keep attacking!")
        elif remaining_hp_percent <= 50:
            print(f"⚔️  You're making progress... Don't give up!")
        else:
            print(f"🛡️  The dark matter persists... Keep fighting!")
    print("=" * 35)

def dissolve_crystal(player, enemy_index, molecule_key):
    """Dissolve crystal with acid or specific solvent"""
    loc = WORLD[player.location]
    enemies = loc.get('enemies', [])
    active_enemies = [e for e in enemies if not e.defeated]
    
    if enemy_index < 1 or enemy_index > len(active_enemies):
        print("\n❌ Invalid enemy number!")
        return
    
    enemy = active_enemies[enemy_index - 1]
    
    if not isinstance(enemy, CrystalEnemy):
        print("\n❌ That's not a crystal enemy!")
        return
    
    # Find molecule in inventory
    found = False
    item_index = None
    item_to_use = None
    
    for i, item in enumerate(player.inventory):
        item_symbol = item.molecule.symbol if hasattr(item, 'molecule') else item.symbol
        if item_symbol == molecule_key or (molecule_key in MOLECULES and MOLECULES[molecule_key].symbol == item_symbol):
            found = True
            item_index = i
            item_to_use = item
            break
    
    if not found:
        print(f"\n❌ You don't have {molecule_key} in your inventory!")
        return
    
    clear_screen()
    print("\n" + "─" * 50)
    print(f"🧪 DISSOLVING: {enemy.name}")
    print("─" * 50)
    
    # Get the actual molecule object for property checking
    molecule_obj = item_to_use.molecule if hasattr(item_to_use, 'molecule') else item_to_use
    
    print(f"\nApplying {molecule_key} to the crystal...")
    success, damage, message = enemy.dissolve_with(molecule_key, molecule_obj)
    
    if damage > 0:
        print(f"💥 {molecule_key} reacts with the crystal! ({damage} damage)")
    print(f"\n{message}")
    
    # Remove molecule from inventory (consumed regardless of whether it worked)
    if hasattr(item_to_use, 'item_id') and item_to_use.item_id in player.decay_timers:
        item_to_use.cancel_timer()
        del player.decay_timers[item_to_use.item_id]
    player.inventory.pop(item_index)
    
    if success:
        print(f"\n✨ {enemy.name} has been completely dissolved!")
        check_and_grant_enemy_reward(player)
        if player.location not in player.rooms_cleared:
            show_location(player)
    elif damage == 0:
        print("\n💡 Hint: This crystal requires a specific substance class to dissolve.")

def check_and_grant_enemy_reward(player):
    """Check if all enemies in current room are defeated and grant reward"""
    loc = WORLD[player.location]
    enemies = loc.get('enemies', [])
    
    # Check if this room has already been cleared
    if player.location in player.rooms_cleared:
        return
    
    # Check if there are enemies and if all are defeated
    if not enemies:
        return
    
    all_defeated = all(enemy.defeated for enemy in enemies)
    
    if all_defeated:
        player.rooms_cleared.add(player.location)
        
        reward = loc.get('enemy_reward')
        if not reward:
            print(f"\n✨ All enemies defeated!")
            return
        
        print(f"\n" + "=" * 70)
        print(f"🏆 ALL ENEMIES DEFEATED! 🏆")
        print(f"=" * 70)
        
        reward_type = reward.get('type')
        reward_value = reward.get('value')
        reward_message = reward.get('message', 'You have been rewarded!')
        
        print(f"\n{reward_message}\n")
        
        if reward_type == 'molecule':
            # Grant a special molecule
            if reward_value and reward_value in MOLECULES:
                molecule = MOLECULES[reward_value]
                loc['items'].append(reward_value)
                print(f"✨ {molecule.name} ({molecule.symbol}) appears in the room!")
                print(f"   Use 'collect {reward_value}' to pick it up.")
            else:
                print(f"⚠️  Reward molecule '{reward_value}' not found in MOLECULES!")
        
        elif reward_type == 'hidden_exit':
            # Trigger hidden exit reveal
            player.reveal_hidden_exit = True
            discover_hidden_exits(player)
        
        elif reward_type == 'energy':
            # Grant energy
            amount = reward_value if reward_value else 10
            player.energy += amount
            print(f"⚡ You gain {amount} energy!")
        
        elif reward_type == 'silicon':
            # Grant silicon atoms
            amount = reward_value if reward_value else 1
            player.silicon_atoms += amount
            print(f"💎 You gain {amount} silicon atom(s)!")
        
        print("=" * 70)

def intro_story():
    """Display the introduction story"""
    clear_screen()
    print("\n" * 2)
    print("╔" + "═" * 69 + "╗")
    print("║" + " " * 25 + "MOLECULAR ODYSSEY" + " " * 27 + "║")
    print("╚" + "═" * 69 + "╝")
    print("\n")
    slow_print("In the beginning, there was the void...", 0.03)
    time.sleep(0.8)
    slow_print("And in that void, you came to be: H₂ - a simple hydrogen molecule.", 0.03)
    time.sleep(0.8)
    slow_print("Two hydrogen atoms, bonded together, drifting through quantum space.", 0.03)
    time.sleep(0.8)
    print("\n")
    slow_print("But you are destined for more than simple existence...", 0.03)
    time.sleep(0.8)
    slow_print("Through fusion, reaction, and transformation, you will become complex.", 0.03)
    time.sleep(0.8)
    slow_print("You will gather the building blocks of life itself.", 0.03)
    time.sleep(0.8)
    print("\n")
    slow_print("Your journey begins now.", 0.03)
    time.sleep(1)
    print("\n" + "═" * 70)
    input("\n✨ Press ENTER to begin your molecular journey...")
    clear_screen()

def draw_minimap(player, view_radius=2):
    """Draw a minimap showing current location, visited rooms, and exits"""
    current_loc = WORLD[player.location]
    cx, cy, cz = current_loc['coords']
    
    # Determine the bounds of the map to display
    min_x = cx - view_radius
    max_x = cx + view_radius
    min_y = cy - view_radius
    max_y = cy + view_radius

    layer_name = "Ground Level" if cz == 0 else f"Level {cz:+d}"
    layer_symbol = "↑" if cz > 0 else "↓" if cz < 0 else "•"
    
    print(f"\n╔═══════════════════════════════╗")
    print(f"║  🗺️  MINIMAP  {layer_symbol} {layer_name:>13}  ║")
    print(f"╠═══════════════════════════════╣")
    
    # Create a grid to store what to display
    # We need twice the resolution to show connections
    grid_height = (max_y - min_y + 1) * 2 - 1
    grid_width = (max_x - min_x + 1) * 6 - 1
    grid = [[' ' for _ in range(grid_width)] for _ in range(grid_height)]
    
    # Place rooms
    for loc_key, loc_data in WORLD.items():
        lx, ly, lz = loc_data['coords']
        if lz != cz:
            continue
        if lx < min_x or lx > max_x or ly < min_y or ly > max_y:
            continue
       
        if loc_data.get('hidden', False) and loc_key not in player.visited_locations:
                continue

        grid_x = (lx - min_x) * 6
        grid_y = (max_y - ly) * 2
        
        if loc_key == player.location:
            grid[grid_y][grid_x] = '@'
        elif loc_key in player.visited_locations:
            grid[grid_y][grid_x] = '■'
        else:
            grid[grid_y][grid_x] = '?'
        
        # Draw connections (only if both rooms are visited)
        if loc_key in player.visited_locations:
            for direction, dest_key in loc_data['exits'].items():
                if dest_key not in player.visited_locations:
                    continue
                
                dest_loc = WORLD[dest_key]
                dx, dy, dz = dest_loc['coords']
                
                # Only draw if on same level and within view
                if dz != cz:
                    continue
                if dx < min_x or dx > max_x or dy < min_y or dy > max_y:
                    continue
                
                # Draw connection line
                if direction == 'east' and dx == lx + 1 and dy == ly:
                    grid[grid_y][grid_x + 2] = '─'
                    grid[grid_y][grid_x + 3] = '─'
                elif direction == 'west' and dx == lx - 1 and dy == ly:
                    grid[grid_y][grid_x - 3] = '─'
                    grid[grid_y][grid_x - 2] = '─'
                elif direction == 'north' and dy == ly + 1 and dx == lx:
                    grid[grid_y - 1][grid_x] = '│'
                elif direction == 'south' and dy == ly - 1 and dx == lx:
                    grid[grid_y + 1][grid_x] = '│'
    
    # Print the grid
    for row in grid:
        print("║ " + ''.join(row) + " ║")
    
    print("╠═══════════════════════════════╣")
    print("║ @ You   ■ Visited   ? Unknown ║")
    print("║ ─│ Connections discovered     ║")
    print("╚═══════════════════════════════╝")
    
    # Show exits
    print("\n  🧭 Exits:")
    exit_symbols = {
        'north': '↑', 'south': '↓', 'east': '→', 'west': '←',
        'up': '⬆', 'down': '⬇'
    }
    
    for direction, destination in current_loc['exits'].items():
        dest_name = WORLD[destination]['name']
        visited_mark = "✓" if destination in player.visited_locations else "?"
        arrow = exit_symbols.get(direction, '→')

        req_state = WORLD[destination].get('required_state')
        req_indicator = ""
        if req_state:
            state_symbols = {'liquid': '💧', 'solid': '❄️ ', 'gas': '💨', 'plasma': '⚡'}
            req_indicator = f" {state_symbols.get(req_state, '')}"
        else:
            req_indicator = "   " 

        print(f"     {arrow} {direction.upper():9s} {dest_name:25s}{req_indicator} [{visited_mark}]")
        
def show_location(player):
    """Display current location information"""
    clear_screen()
    loc = WORLD[player.location]
    cx, cy, cz = loc['coords']
    if 0.5 not in {cx, cy, cz}:
        draw_minimap(player)
    else:
        current_loc = WORLD[player.location]
        print(f"\n╔{'═' * 68}╗")
        print(f"║{' ' * 25}🔀 TRANSITION ROOM{' ' * 25}║")
        print(f"╚{'═' * 68}╝")
        print()
        print("\n  🧭 Exits:")
        exit_symbols = {
            'north': '↑', 'south': '↓', 'east': '→', 'west': '←',
            'up': '⬆', 'down': '⬇'
        }
        for direction, destination in current_loc['exits'].items():
            dest_name = WORLD[destination]['name']
            visited_mark = "✓" if destination in player.visited_locations else "?"
            arrow = exit_symbols.get(direction, '→')

            req_state = WORLD[destination].get('required_state')
            req_indicator = ""
            if req_state:
                state_symbols = {'liquid': '💧', 'solid': '❄️ ', 'gas': '💨', 'plasma': '⚡'}
                req_indicator = f" {state_symbols.get(req_state, '')}"
            else:
                req_indicator = "   "

            print(f"     {arrow} {direction.upper():9s} {dest_name:25s}{req_indicator} [{visited_mark}]")
    print("\n" + "=" * 70)
    print(f"📍 {loc['name']}")
    print("=" * 70)
    print_formatted(f"    {loc['description']}", max_width=67)
    print()
    
    # Show current form
    print(f"🧬 You are: {player.current_form.name} ({player.current_form.symbol})")
    print(f"   State: {player.current_form.state.upper()}")

    if player.current_form.properties:
        interesting_props = [p for p in player.current_form.properties 
                            if p not in ['diatomic', 'organic building block']]
        if interesting_props:
            print(f"   ✨ {', '.join(interesting_props[:3])}")
    print()

    # Show aparatuses
    if loc['apparatuses']:
        print("🔧 APPARATUS AVAILABLE:")
        for app_name, app_data in loc['apparatuses'].items():
            print(f"   • {app_data['name']}")
            print_formatted(f"     {app_data['description']}")
            print(f"      Required: {app_data['requires']}")
        print()

    # Show items
    if loc['items']:
        energy_count = loc['items'].count('energy')
        other_items = [i for i in loc['items'] if i != 'energy']
        
        items_display = []
        if energy_count > 0:
            items_display.append(f"⚡ energy ({energy_count})")
        if other_items:
            items_display.extend(other_items)

        print(f"👁️  You observe: {', '.join(items_display)}")
        print()

    # Hidden Exit Hint
    if loc['hidden_exits']:
        print(f"💡 Something feels unusual about this place...")
        print()

    # Show enemies
    if loc.get('enemies'):
        active_enemies = [e for e in loc['enemies'] if not e.defeated]
        if active_enemies:
            print("⚔️  ⚠️  DANGER - ENEMIES PRESENT ⚠️")
            print("─" * 70)
            for i, enemy in enumerate(active_enemies, 1):
                if isinstance(enemy, AntimatterEnemy):
                    print(f"   {i}. 💥 {enemy.name} ({enemy.symbol}) - Antimatter")
                    print(f"      Requires {enemy.required_matter} to annihilate")
                elif isinstance(enemy, DarkMatterEnemy):
                    print(f"   {i}. 🌑 {enemy.name}")
                    print(f"      {enemy.get_hp_bar()}")
                elif isinstance(enemy, CrystalEnemy):
                    print(f"   {i}. 💎 {enemy.name}")
                    print(f"      {enemy.get_status()}")
            print("─" * 70)
            print()

def discover_hidden_exits(player):
    """helper function for revealing hidden exits"""
    loc = WORLD[player.location]
    e = loc['exits']
    h = loc['hidden_exits']
    if player.reveal_hidden_exit == True:
        e.update(h)
        h.clear()
        loc['hidden'] = False

def show_full_map(player):
    """Show a larger map view with all layers"""
    print("\n" + "═" * 70)
    print("🗺️  WORLD MAP")
    print("═" * 70)
    
    # Get all z-levels that have been visited
    z_levels = sorted(set(WORLD[loc]['coords'][2] for loc in player.visited_locations))
    
    if not z_levels:
        z_levels = [0]
    
    for z in z_levels:
        if z != int(z):
            continue
        # Find bounds for this z-level
        locations_at_z = [(loc_key, loc) for loc_key, loc in WORLD.items() 
                         if loc['coords'][2] == z and loc_key in player.visited_locations]
        
        if not locations_at_z:
            continue
        
        coords = [loc['coords'] for _, loc in locations_at_z]
        min_x = min(c[0] for c in coords)
        max_x = max(c[0] for c in coords)
        min_y = min(c[1] for c in coords)
        max_y = max(c[1] for c in coords)
        
        # Add padding
        min_x -= 1
        max_x += 1
        min_y -= 1
        max_y += 1
        
        # Layer header
        layer_name = "Ground Level" if z == 0 else f"Level {z:+d}"
        layer_symbol = "↑" if z > 0 else "↓" if z < 0 else "•"
        
        # Calculate width for border
        grid_width = (max_x - min_x + 1) * 2 - 1
        border_width = grid_width + 2
        
        min_border_width = 37
        if border_width < min_border_width:
            border_width = min_border_width

        print(f"\n╔{'═' * border_width}╗")
        # Center the layer name within the border
        layer_text = f" {layer_symbol} {layer_name} "
        padding = border_width - len(layer_text)
        left_pad = padding // 2
        right_pad = padding - left_pad
        print(f"║{' ' * left_pad}{layer_text}{' ' * right_pad}║")
        print(f"╠{'═' * border_width}╣")

        # Create a grid to store what to display (with connections)
        grid_height = (max_y - min_y + 1) * 2 - 1
        grid = [[' ' for _ in range(grid_width)] for _ in range(grid_height)]

        # Place rooms
        for loc_key, loc_data in WORLD.items():
            lx, ly, lz = loc_data['coords']
            if lz != z:
                continue
            if lx < min_x or lx > max_x or ly < min_y or ly > max_y:
                continue

            # Only show if visited
            if loc_key not in player.visited_locations:
                continue

            grid_x = (lx - min_x) * 2
            grid_y = (max_y - ly) * 2

            if loc_key == player.location:
                grid[grid_y][grid_x] = '@'
            else:
                grid[grid_y][grid_x] = '■'

            # Draw connections (only if both rooms are visited)
            for direction, dest_key in loc_data['exits'].items():
                if dest_key not in player.visited_locations:
                    continue

                dest_loc = WORLD[dest_key]
                dx, dy, dz = dest_loc['coords']

                # Only draw if on same level and within view
                if dz != z:
                    continue
                if dx < min_x or dx > max_x or dy < min_y or dy > max_y:
                    continue

                # Draw connection line
                if direction == 'east' and dx == lx + 1 and dy == ly:
                    if grid[grid_y][grid_x + 1] == ' ':
                        grid[grid_y][grid_x + 1] = '─'
                elif direction == 'west' and dx == lx - 1 and dy == ly:
                    if grid[grid_y][grid_x - 1] == ' ':
                        grid[grid_y][grid_x - 1] = '─'
                elif direction == 'north' and dy == ly + 1 and dx == lx:
                    if grid[grid_y - 1][grid_x] == ' ':
                        grid[grid_y - 1][grid_x] = '│'
                elif direction == 'south' and dy == ly - 1 and dx == lx:
                    if grid[grid_y + 1][grid_x] == ' ':
                        grid[grid_y + 1][grid_x] = '│'

        # Print the grid
        for row in grid:
            row_str = ''.join(row)
            # Calculate padding to center the grid
            grid_padding = (border_width - len(row_str)) // 2
            print("║" + ' ' * grid_padding + row_str + ' ' * (border_width - len(row_str) - grid_padding) + "║")

        print(f"╠{'═' * border_width}╣")
        # Center the legend text
        legend = " @ Current   ■ Visited   ─│ Paths "
        legend_padding = (border_width - len(legend)) // 2
        print(f"║{' ' * legend_padding}{legend}{' ' * (border_width - len(legend) - legend_padding)}║")
        print(f"╚{'═' * border_width}╝")

    # Summary
    print("\n" + "─" * 70)
    print(f"  📊 Exploration Progress:")
    print(f"     Locations discovered: {len(player.visited_locations)}/{len(WORLD)}")

    # Calculate percentage
    percentage = (len(player.visited_locations) / len(WORLD)) * 100
    print(f"     Completion: {percentage:.1f}%")

    # Show progress bar
    bar_length = 30
    filled = int(bar_length * percentage / 100)
    bar = '█' * filled + '░' * (bar_length - filled)
    print(f"     [{bar}]")

    transition_rooms = [
        (loc_key, loc) for loc_key, loc in WORLD.items()
        if loc_key in player.visited_locations and loc['coords'][2] != int(loc['coords'][2])
    ]
    
    if transition_rooms:
        print(f"\n  🔀 Transition Rooms (between floors):")
        for loc_key, loc in transition_rooms:
            z = loc['coords'][2]
            between = f"between {int(z)} and {int(z)+1}" if z > 0 else f"between {int(z)-1} and {int(z)}"
            print(f"     • {loc['name']} {between}")

    # Show apparatus locations
    apparatus_locations = []
    for loc_key, loc in WORLD.items():
        if loc_key in player.visited_locations and loc.get('apparatuses'):
            for app_key, app_data in loc['apparatuses'].items():
                apparatus_locations.append((loc['name'], app_data['name']))

    if apparatus_locations:
        print(f"\n  🔧 Apparatuses Found:")
        for loc_name, app_name in apparatus_locations:
            print(f"     • {app_name} - Located in {loc_name}")

    print("═" * 70)

def show_inventory(player):
    """Display player inventory"""
    print("\n" + "═" * 70)
    print("🎒 INVENTORY")
    print("═" * 70)
    if not player.inventory:
        print("  📭 Empty - You need to collect molecules!")
        print("\n💡 Tip: Use 'collect <item>' to pick up molecules you find")
    else:
        # Group items by type
        radioactive_items = []
        regular_items = []
        
        for item in player.inventory:
            if hasattr(item, 'molecule'):
                is_radioactive = (hasattr(item, 'item_id') and item.item_id in player.decay_timers)
                if is_radioactive:
                    radioactive_items.append(item)
                else:
                    regular_items.append(item)
            else:
                regular_items.append(item)
        
        # Display radioactive items first (they're urgent!)
        if radioactive_items:
            print("\n  ☢️  RADIOACTIVE (UNSTABLE):")
            print("  " + "─" * 66)
            for item in radioactive_items:
                mol = item.molecule
                remaining = item.get_remaining_time()
                print(f"     • {mol.name} ({mol.symbol}) - ⏱️  {remaining:.1f}s until decay")
            print()
        
        # Display regular items grouped by count
        if regular_items:
            print("  📦 STABLE MOLECULES:")
            print("  " + "─" * 66)
            item_counts = {}
            for item in regular_items:
                mol = item.molecule if hasattr(item, 'molecule') else item
                key = (mol.symbol, mol.state)
                if key not in item_counts:
                    item_counts[key] = {'molecule': mol, 'count': 0}
                item_counts[key]['count'] += 1
            
            for (symbol, state), data in sorted(item_counts.items()):
                mol = data['molecule']
                count = data['count']
                count_display = f" ×{count}" if count > 1 else ""
                print(f"     • {mol.name} ({mol.symbol}) - {state}{count_display}")
    
    print("\n" + "═" * 70)
    print("📊 Statistics:")
    print(f"   Total items: {len(player.inventory)}")
    print(f"   Key molecules collected: {len(player.collected_molecules)}/{len(REQUIRED_MOLECULES)}")
    print(f"   Completion: {(len(player.collected_molecules)/len(REQUIRED_MOLECULES)*100):.1f}%")
    print("═" * 70)

def show_reactions(player):
    """Show available reactions based on current form and inventory"""
    print("\n" + "═" * 70)
    print("⚗️  AVAILABLE CHEMICAL REACTIONS")
    print("═" * 70)
    
    reactions = get_possible_reactions(player)
    if reactions:
        print(f"\n💡 You can perform {len(reactions)} reaction(s):\n")
        for i, (name, req, products, uses_self) in enumerate(reactions, 1):
            req_str = ", ".join([f"{count}×{symbol}" for symbol, count in req.items()])
            products_str = ", ".join([f"{count}×{symbol}" for symbol, count in products])
            
            # Color code based on whether it uses player
            marker = "🔄" if uses_self else "🧪"
            
            print(f"  {marker} {i}. {name}")
            print(f"     Requires: {req_str}")
            print(f"     Produces: {products_str}")
            if uses_self:
                print(f"     ⚠️  Uses your current form!")
            print()
    else:
        print("\n  ❌ No reactions available with current form and inventory.")
        print("\n💡 Tips:")
        print("   • Collect more molecules from your surroundings")
        print("   • Gather energy to break molecular bonds")
    print("═" * 70)

def get_possible_reactions(player):
    """Return list of possible reactions"""
    reactions = []
    
    # Create a "virtual inventory" that includes the player's current form
    all_available = []
    for item in player.inventory:
        if hasattr(item, 'molecule'):
            #all_available.append(item.molecule.symbol)
            continue
        else:
            all_available.append(item.symbol)
    all_available.append(player.current_form.symbol)  # Add player's current form
    
    # Helper to count available atoms/molecules
    def count_available(symbol):
        return all_available.count(symbol)
    
    # Mixing
    if count_available('HNO₃') >= 1 and count_available('HCl') >= 3:
        uses_self = False
        reactions.append(("Mix Aqua Regia",
                         {'HNO₃': 1, 'HCl': 3},
                         [('Aqua-Regia', 1)],
                         uses_self))
    
    # H2 bond
    if count_available('H₂') >= 1 and player.energy > 3:
        uses_self = (player.current_form.symbol == 'H₂')
        reactions.append(("Break H₂ bond → 2H atoms", 
                         {'H₂': 1, 'energy': 4}, 
                         [('H', 2)], 
                         uses_self))
    if count_available('D₂') >= 1 and player.energy > 3:
        uses_self = False
        reactions.append(("Break D₂ bond → 2H-2 atoms",
                         {'D₂': 1, 'energy': 4},
                         [('H-2', 2)],
                         uses_self))
    if count_available('H') >= 2:
        uses_self = (player.current_form.symbol == 'H')
        reactions.append(("Form a H₂ bond",
                         {'H': 2},
                         [('H2', 1), ('energy', 4)],
                         uses_self))

    # Ionize Hydrogen
    if count_available('H') >= 1 and player.energy > 13:
        uses_self = False
        reactions.append(("Ionize Hydrogen to elementary particles", 
                         {'H': 1, 'energy': 14},
                         [('Electron', 1), ('Proton', 1)],
                          uses_self))

    # Ozone
    if count_available('O₂') >= 3 and player.energy > 2:
        uses_self = (player.current_form.symbol == 'O₂')
        reactions.append(("Form Ozone",
                         {'O₂': 3, 'energy': 3},
                         [('O3', 2)],
                         uses_self))
    if count_available('O₃') >= 2:
        uses_self = (player.current_form.symbol == 'O₃')
        reactions.append(("Decompose Ozone",
                         {'O₃': 2},
                         [('O2', 3), ('energy', 3)],
                         uses_self))

    # Stuff
    if count_available('Kr') >= 1 and count_available('F₂') >= 1 and player.energy > 5:
        uses_self = False
        reactions.append(("Synthesize Kryptondifluoride",
                         {'Kr': 1, 'F₂': 1, 'energy': 6},
                         [('KrF2', 1)],
                         uses_self))
    if count_available('C₂H₄O₂') >= 2 and count_available('Na₂CO₃') >= 1 and player.energy > 1:
        uses_self = False
        reactions.append(("Synthesize Sodium Acetate",
                         {'C₂H₄O₂': 2, 'Na₂CO₃': 1, 'energy': 2},
                         [('Sodiumacetate', 2), ('energy', 3), ('CO2', 1), ('H2O', 1)],
                         uses_self))
    if count_available('CrCl₃') >= 2 and count_available('H₂') >= 1 and player.energy > 2:
        uses_self = False
        reactions.append(("Reduce Chromium(III)-Chloride",
                         {'CrCl₃': 2, 'H₂': 1, 'energy': 3},
                         [('CrCl2', 2), ('HCl', 2)],
                         uses_self))
    if count_available('CrCl₂') >= 2 and count_available('H₂O') >= 2 and count_available('Sodiumacetate') >= 4 and player.energy > 4:
        uses_self = False
        reactions.append(("Synthesize Chromiumacetate",
                         {'CrCl₂': 2, 'H₂O': 2, 'Sodiumacetate': 4, 'energy': 5},
                         [('NaCl', 4), ('Chromiumacetate', 2), ('energy', 3)],
                         uses_self))
    
    # Water
    if count_available('H₂') >= 2 and count_available('O₂') >= 1 and player.energy > 0:
        uses_self = (player.current_form.symbol in ['H₂', 'O₂'])
        reactions.append(("2H₂ + O₂ → 2H₂O", 
                         {'H₂': 2, 'O₂': 1, 'energy': 1}, 
                         [('H2O', 2), ('energy', 2)], 
                         uses_self))
    if count_available('H₂O') >= 2 and player.energy > 1:
        uses_self = (player.current_form.symbol in ['H₂O'])
        reactions.append(("2H₂O → 2H₂ + O₂",
                         {'H₂O': 2, 'energy': 2},
                         [('H2', 2), ('O2', 1), ('energy', 1)],
                         uses_self))
    if count_available('D₂O') >= 2 and player.energy > 1:
        uses_self = False
        reactions.append(("2D₂O → 2D₂ + O₂",
                         {'D₂O': 2, 'energy': 2},
                         [('D2', 2), ('O2', 1), ('energy', 1)],
                         uses_self))

    # C + O2 -> CO2 (combustion)
    if count_available('C') >= 1 and count_available('O₂') >= 1 and player.energy > 1:
        uses_self = (player.current_form.symbol in ['C', 'O₂'])
        reactions.append(("C + O₂ → CO₂ (combustion)",
                         {'C': 1, 'O₂': 1, 'energy': 2},
                         [('CO2', 1), ('energy', 3)],
                         uses_self))

    # CO2 + 2Mg -> C + 2MgO
    if count_available('CO₂') >= 1 and count_available('Mg') >= 2 and player.energy > 1:
        uses_self = (player.current_form.symbol in ['CO₂', 'Mg'])
        reactions.append(("CO₂ + Mg → C + 2MgO",
                         {'CO₂': 1, 'Mg': 2, 'energy': 2},
                         [('C', 1), ('MgO', 2)],
                         uses_self))
    
    # C + 4H -> CH4
    if count_available('CO₂') >= 1 and count_available('H₂') >= 4 and player.energy > 0:
        uses_self = (player.current_form.symbol in ['CO₂', 'H₂'])
        reactions.append(("CO₂ + 4H₂ → CH₄ + 2H₂O (methane)", 
                         {'CO₂': 1, 'H₂': 4, 'energy': 1}, 
                         [('CH4', 1), ('H2O', 2), ('energy', 2)], 
                         uses_self))

    # Ribose pathway
    if count_available('C₂H₄O') >= 1 and count_available('H₂O') >= 1 and player.energy > 1:
        uses_self = (player.current_form.symbol in ['C₂H₄O', 'H₂O'])
        reactions.append(("Hydration of Ethyleneoxide",
                         {'C₂H₄O': 1, 'H₂O': 1, 'energy': 2},
                         [('Ethyleneglycol', 1), ('energy', 1)],
                         uses_self))
    if count_available('Ethyleneglycol') >= 1 and count_available('H₂O₂') >= 1 and player.energy > 1 and count_available('FeSO₄') >= 1:
        uses_self = (player.current_form.symbol in ['Ethyleneglycol', 'H₂O₂'])
        reactions.append(("Oxidation of Ethyleneglycol",
                         {'Ethyleneglycol': 1, 'H₂O₂': 1, 'energy': 2},
                         [('2-Hydroxyethanal', 1), ('energy', 5), ('H2O', 2)],
                         uses_self))
    if count_available('CH₂O') >= 1 and count_available('2-Hydroxyethanal') >= 2 and player.energy > 24 and count_available('CaCO₃') >= 1:
        uses_self = (player.current_form.symbol in ['CH₂O', '2-Hydroxyethanal'])
        reactions.append(("Ribose Synthesis",
                         {'CH₂O': 1, '2-Hydroxyethanal': 2, 'energy': 25},
                         [('Ribose', 1)],
                         uses_self))

    # Alkohols
    if count_available('CO₂') >= 1 and count_available('H₂') >= 3 and player.energy > 0:
        uses_self = (player.current_form.symbol in ['CO₂', 'H₂'])
        reactions.append(("CO₂ + 3H₂ → CH₃OH + H₂O",
                         {'CO₂': 1, 'H₂': 3, 'energy': 1},
                         [('Methanol', 1), ('H2O', 1), ('energy', 1)],
                         uses_self))
    if count_available('CO') >= 1 and count_available('H₂') >= 2 and player.energy > 0:
        uses_self = (player.current_form.symbol in ['CO', 'H₂'])
        reactions.append(("CO + 2H₂ → CH₃OH",
                         {'CO': 1, 'H₂': 2, 'energy': 1},
                         [('Methanol', 1), ('energy', 2)],
                         uses_self))

    # Bromation of alkanes
    if count_available('CH₃OH') >= 1 and count_available('HBr') >= 2 and player.energy > 1:
        uses_self = (player.current_form.symbol in ['CH₃OH', 'HBr'])
        reactions.append(("CH₃OH + HBr (excess) → CH₃Br + H₂O",
                         {'CH₃OH': 1, 'HBr': 2},
                         [('Bromomethane', 1), ('H2O', 1)],
                         uses_self))
    if count_available('C₂H₅OH') >= 1 and count_available('HBr') >= 2 and player.energy > 1:
        uses_self = (player.current_form.symbol in ['C₂H₅OH', 'HBr'])
        reactions.append(("C₂H₅OH + HBr (excess) → C₂H₅Br + H₂O",
                         {'C₂H₅OH': 1, 'HBr': 2},
                         [('Bromoethane', 1), ('H2O', 1)],
                         uses_self))
    if count_available('1-Butanol') >= 1 and count_available('HBr') >= 2 and player.energy > 1:
        uses_self = (player.current_form.symbol in ['1-Butanol', 'HBr'])
        reactions.append(("1-Butanol + HBr (excess) → 1-Bromobutane + H₂O",
                         {'1-Butanol': 1, 'HBr': 2},
                         [('Bromobutane', 1), ('H2O', 1)],
                         uses_self))
    if count_available('1-Octanol') >= 1 and count_available('HBr') >= 2 and player.energy > 1:
        uses_self = (player.current_form.symbol in ['1-Octanol', 'HBr'])
        reactions.append(("1-Octanol + HBr (excess) → 1-Bromooctane + H₂O",
                         {'1-Octanol': 1, 'HBr': 2},
                         [('Bromooctane', 1), ('H2O', 1)],
                         uses_self))


    # CH4 -> ethan -> propan -> butan -> pentan -> hexan ... (gas -> solid)
    if count_available('CH₃Br') >= 2 and player.energy > 4 and count_available('Na') >= 2:
        uses_self = (player.current_form.symbol == 'CH₃Br')
        reactions.append(("Chain elongation Methane -> Ethane",
                          {'CH₃Br': 2, 'energy': 5, 'Na': 2},
                         [('Ethane', 1), ('NaBr', 2)],
                         uses_self))
    if count_available('C₂H₅Br') >= 1 and count_available('1-Bromobutane') >= 1 and player.energy > 4 and count_available('Na') >= 2:
        uses_self = (player.current_form.symbol in ['C₂H₅Br', '1-Bromobutane'])
        reactions.append(("Chain elongation Ethane -> Hexane",
                          {'C₂H₅Br': 1, '1-Bromobutane': 1, 'energy': 5, 'Na': 2},
                         [('Hexane', 1), ('NaBr', 2)],
                         uses_self))
    if count_available('1-Bromohexane') >= 1 and count_available('C₂H₅Br') >= 1 and player.energy > 4 and count_available('Na') >= 2:
        uses_self = (player.current_form.symbol in ['1-Bromohexane', 'C₂H₅Br'])
        reactions.append(("Chain elongation Hexane -> Octane",
                          {'1-Bromohexane': 1, 'C₂H₅Br': 1, 'energy': 5, 'Na': 2},
                         [('Octane', 1), ('NaBr', 2)],
                         uses_self))
    if count_available('1-Bromooctane') >= 1 and count_available('C₂H₅Br') >= 1 and player.energy > 4 and count_available('Na') >= 2:
        uses_self = (player.current_form.symbol in ['1-Bromooctane', 'C₂H₅Br'])
        reactions.append(("Chain elongation Octane -> Decane",
                          {'1-Bromooctane': 1, 'C₂H₅Br': 1, 'energy': 5, 'Na': 2},
                         [('Decane', 1), ('NaBr', 2)],
                         uses_self))
    if count_available('1-Bromodecane') >= 1 and count_available('1-Bromooctane') >= 1 and player.energy > 4 and count_available('Na') >= 2:
        uses_self = (player.current_form.symbol in ['1-Bromodecane', '1-Bromooctane'])
        reactions.append(("Chain elongation Decane -> Octadecane",
                          {'1-Bromodecane': 1, '1-Bromooctane': 1, 'energy': 5, 'Na': 2},
                         [('Octadecane', 1), ('NaBr', 2)],
                         uses_self))

    # Uracil -> Thymine
    if count_available('Uracil') >= 1 and count_available('CH₃OH') >= 1 and player.energy > 10:
        uses_self = False
        reactions.append(("Methylation of Uracil",
                          {'Uracil': 1, 'CH₃OH': 1, 'energy': 11},
                         [('Thymine', 1), ('H2O', 1), ('energy', 12)],
                         uses_self))
    
    # Urea Pathway
    if count_available('N') >= 1 and count_available('H') >= 3:
        uses_self = (player.current_form.symbol in ['N', 'H'])
        reactions.append(("N + 3H → NH₃ (ammonia)", 
                         {'N': 1, 'H': 3}, 
                         [('NH3', 1), ('energy', 1)], 
                         uses_self))
    if count_available('CO') >= 1 and count_available('Cl₂') >= 1:
        uses_self = (player.current_form.symbol in ['CO', 'Cl₂'])
        reactions.append(("Phosgene synthesis",
                         {'CO': 1, 'Cl₂': 1},
                         [('COCl2', 1), ('energy', 10)],
                         uses_self))
    if count_available('NH₃') >= 2 and count_available('COCl₂') >= 1 and player.energy > 2:
        uses_self = (player.current_form.symbol in ['NH₃', 'COCl₂'])
        reactions.append(("Urea synthesis",
                          {'NH₃': 2, 'COCl₂': 1, 'energy': 3},
                         [('Urea', 1), ('HCl', 2), ('energy', 1)],
                         uses_self))
    if count_available('N₂') >= 1 and player.energy > 8:
        uses_self = (player.current_form.symbol == 'N₂')
        reactions.append(("Break N₂ bond → 2N atoms", 
                         {'N₂': 1, 'energy': 9}, 
                         [('N', 2)], 
                         uses_self))
    # Form Br2 bond
    if count_available('Br') >= 2:
        uses_self = (player.current_form.symbol == 'Br')
        reactions.append(("Form a Br₂ bond",
                         {'Br': 2},
                         [('Br2', 1), ('energy', 4)],
                         uses_self))

    # Break apart S8
    if count_available('S₈') >= 1 and player.energy > 7:
        uses_self = (player.current_form.symbol == 'S₈')
        reactions.append(("Break apart S₈ → 8S atoms",
                         {'S₈': 1, 'energy': 8},
                         [('S', 8)],
                         uses_self))

    # ATP Pathway
    if count_available('P₄') >= 1 and player.energy > 3:
        uses_self = (player.current_form.symbol == 'P₄')
        reactions.append(("Break apart P₄ → 4P atoms",
                         {'P₄': 1, 'energy': 4},
                         [('P', 4)],
                         uses_self))
    if count_available('P') >= 4:
        uses_self = (player.current_form.symbol == 'P')
        reactions.append(("Form P₄",
                         {'P': 4},
                         [('P4', 1), ('energy', 4)],
                         uses_self))
    if count_available('P₄') >= 1 and count_available('O₂') >= 5 and count_available('H₂O') >= 6 and player.energy >= 4:
        uses_self = (player.current_form.symbol in ['P₄', 'O₂', 'H₂O'])
        reactions.append(("P₄ + 5O₂ + 6H₂O → 4H₃PO₄ (phosphoric acid synthesis)",
                        {'P₄': 1, 'O₂': 5, 'H₂O': 6, 'energy': 4},
                        [('H3PO4', 4)],
                        uses_self))
    if count_available('Adenine') >= 1 and count_available('Ribose') >= 1 and player.energy >= 3:
        uses_self = (player.current_form.symbol in ['Adenine', 'Ribose'])
        reactions.append(("Adenine + Ribose → Adenosine (nucleoside formation)",
                        {'Adenine': 1, 'Ribose': 1, 'energy': 3},
                        [('Adenosine', 1), ('H2O', 1)],
                        uses_self))
    if count_available('Adenosine') >= 1 and count_available('H₃PO₄') >= 1 and player.energy >= 3:
        uses_self = (player.current_form.symbol in ['Adenosine', 'H₃PO₄'])
        reactions.append(("Adenosine + H₃PO₄ → AMP + H₂O (first phosphorylation)",
                        {'Adenosine': 1, 'H₃PO₄': 1, 'energy': 3},
                        [('AMP', 1), ('H2O', 1)],
                        uses_self))
    if count_available('AMP') >= 1 and count_available('H₃PO₄') >= 1 and player.energy >= 4:
        uses_self = (player.current_form.symbol in ['AMP', 'H₃PO₄'])
        reactions.append(("AMP + H₃PO₄ → ADP + H₂O (second phosphorylation)",
                        {'AMP': 1, 'H₃PO₄': 1, 'energy': 4},
                        [('ADP', 1), ('H2O', 1)],
                        uses_self))
    if count_available('ADP') >= 1 and count_available('H₃PO₄') >= 1 and player.energy >= 5:
        uses_self = (player.current_form.symbol in ['ADP', 'H₃PO₄'])
        reactions.append(("ADP + H₃PO₄ → ATP + H₂O (third phosphorylation)",
                        {'ADP': 1, 'H₃PO₄': 1, 'energy': 5},
                        [('ATP', 1), ('H2O', 1)],
                        uses_self))

    # Production of Halohydrogens
    if count_available('H₂') >= 1 and count_available('I₂') >= 1 and player.energy > 2 and count_available('Pt') >= 1:
        uses_self = (player.current_form.symbol in ['I₂', 'H₂'])
        reactions.append(("Form Hydrogen Iodide",
                          {'H₂': 1, 'I₂': 1, 'energy': 3},
                         [('HI', 2)],
                         uses_self))
    if count_available('HI') >= 2:
        uses_self = (player.current_form.symbol == 'HI')
        reactions.append(("Decompose Hydrogen Iodide",
                         {'HI': 2},
                         [('H2', 1), ('I2', 1), ('energy', 3)],
                         uses_self))
    if count_available('KBr') >= 2 and count_available('H₂SO₄') >= 1 and player.energy > 0:
        uses_self = (player.current_form.symbol in ['KBr', 'H₂SO₄'])
        reactions.append(("Form Hydrogen Bromide",
                          {'KBr': 2, 'H₂SO₄': 1, 'energy': 1},
                         [('HBr', 2), ('K2SO4', 1), ('energy', 3)],
                         uses_self))
    if count_available('NaBr') >= 2 and count_available('H₃PO₄') >= 1 and player.energy > 0:
        uses_self = (player.current_form.symbol in ['NaBr', 'H₃PO₄'])
        reactions.append(("Form Hydrogen Bromide",
                          {'NaBr': 2, 'H₃PO₄': 1, 'energy': 1},
                         [('HBr', 2), ('Na2HPO4', 1), ('energy', 1)],
                         uses_self))
    if count_available('HBr') >= 2 and count_available ('K₂SO₄') >= 1 and player.energy > 2:
        uses_self = (player.current_form.symbol in ['HBr', 'K₂SO₄'])
        reactions.append(("Decompose Hydrogen Bromide",
                          {'HBr': 2, 'K₂SO₄': 1, 'energy': 3},
                         [('KBr', 2), ('H2SO4', 1), ('energy', 1)],
                         uses_self))
    if count_available('NaCl') >= 2 and count_available('H₂SO₄') >= 1 and player.energy > 0:
        uses_self = (player.current_form.symbol in ['NaCl', 'H₂SO₄'])
        reactions.append(("Form Hydrogen Chloride",
                          {'NaCl': 2, 'H₂SO₄': 1, 'energy': 1},
                         [('HCl', 2), ('Na2SO4', 1), ('energy', 3)],
                         uses_self))
    if count_available('HCl') >= 2 and count_available ('Na₂SO₄') >= 1 and player.energy > 2:
        uses_self = (player.current_form.symbol in ['HCl', 'Na₂SO₄'])
        reactions.append(("Decompose Hydrogen Chloride",
                          {'HCl': 2, 'Na₂SO₄': 1, 'energy': 3},
                         [('NaCl', 2), ('H2SO4', 1), ('energy', 1)],
                         uses_self))
    if count_available('CaF₂') >= 1 and count_available('H₂SO₄') >= 1 and player.energy > 0:
        uses_self = (player.current_form.symbol in ['CaF₂', 'H₂SO₄'])
        reactions.append(("Form Hydrogen Fluoride",
                          {'CaF₂': 1, 'H₂SO₄': 1, 'energy': 1},
                         [('HF', 2), ('CaSO4', 1), ('energy', 3)],
                         uses_self))
    if count_available('HF') >= 2 and count_available ('CaSO₄') >= 1 and player.energy > 2:
        uses_self = (player.current_form.symbol in ['HF', 'CaSO₄'])
        reactions.append(("Decompose Hydrogen Fluoride",
                          {'HF': 2, 'CaSO₄': 1, 'energy': 3},
                         [('CaF2', 1), ('H2SO4', 1), ('energy', 1)],
                         uses_self))

    # Minerals
    if count_available('Fe') >= 1 and count_available ('H₂SO₄') >= 1 and player.energy > 1:
        uses_self = False
        reactions.append(("Form Iron(II) Sulfate",
                          {'Fe': 1, 'H₂SO₄': 1, 'energy': 2},
                         [('H2', 1), ('FeSO4', 1), ('energy', 1)],
                         uses_self))
    
    # Silicon Production
    if count_available('SiO₂') >= 1 and count_available('C') >= 2 and player.energy > 3:
        uses_self = False
        reactions.append(("Produce Silicon",
                          {'SiO₂': 1, 'C': 2, 'energy': 4},
                         [('Si', 1), ('CO', 2)],
                         uses_self))

    # Photosynthesis and cellular breathing
    if count_available('CO₂') >= 6 and count_available('H₂O') >= 6 and player.energy > 29 and 'Chlorophyll-a' in player.collected_molecules:
        uses_self = (player.current_form.symbol in ['CO₂', 'H₂O'])
        reactions.append(("6CO₂ + 6H₂O -> C₆H₁₂O₆ + 6O₂ (Photosynthesis)",
                         {'CO₂': 6, 'H₂O': 6, 'energy': 30},
                         [('O2', 6), ('Glucose', 1)],
                         uses_self))
    if count_available('O₂') >= 6 and count_available('C₆H₁₂O₆') >= 1 and 'Heme' in player.collected_molecules:
        uses_self = (player.current_form.symbol in ['O₂', 'C₆H₁₂O₆'])
        reactions.append(("C₆H₁₂O₆ + 6O₂ -> 6CO₂ + 6H₂O (Cellular Respiration)",
                         {'O₂': 6, 'C₆H₁₂O₆': 1},
                         [('H2O', 6), ('CO2', 6), ('energy', 30)],
                         uses_self))

    inventory_only = all_available[:-1] 

    def affordable(requirements, uses_self):
        for symbol, count in requirements.items():
            if symbol == 'energy':
                continue
            have = inventory_only.count(symbol)
            if uses_self and symbol == player.current_form.symbol:
                have += 1
            if have < count:
                return False
        return True

    return [r for r in reactions if affordable(r[1], r[3])]
#    return reactions

def perform_reaction(player, reaction_index):
    """Execute a chemical reaction"""
    reactions = get_possible_reactions(player)
    if reaction_index < 1 or reaction_index > len(reactions):
        print("Invalid reaction number.")
        return

    reaction_name, requirements, products, uses_self = reactions[reaction_index - 1]

    if uses_self:
        can_do_without_self = True
        for symbol, count in requirements.items():
            if symbol == 'energy':
                continue
            # Count in inventory only (excluding player form)
            inv_count = sum(1 for item in player.inventory 
                           if (hasattr(item, 'molecule') and item.molecule.symbol == symbol) or
                              (hasattr(item, 'symbol') and item.symbol == symbol))
            if inv_count < count:
                can_do_without_self = False
                break
        
        if can_do_without_self:
            print("\n" + "─" * 70)
            print("⚗️  REACTION CHOICE")
            print("─" * 70)
            print(f"\nYou can perform this reaction in two ways:")
            print(f"\n  1. 🔄 Use your current form ({player.current_form.symbol})")
            print(f"     → You will transform into the first product")
            print(f"\n  2. 🧪 Use only inventory molecules")
            print(f"     → You will remain as {player.current_form.symbol}")
            print()
            
            choice = input("Choose option (1 or 2): ").strip()
            
            if choice == '1':
                uses_self = True
                print(f"\n🔄 Using your current form...")
            elif choice == '2':
                uses_self = False
                print(f"\n🧪 Using inventory only...")
            else:
                print("\n❌ Invalid choice. Reaction cancelled.")
                return

    # Helper function to remove from inventory or player
    def consume_reactants(requirements, uses_self):
        # Handle energy separately
        if 'energy' in requirements:
            player.energy -= requirements['energy']

        # Create a list of what we need to remove
        to_remove = {}
        for symbol, count in requirements.items():
            if symbol != 'energy':
                to_remove[symbol] = count

        # If reaction uses player's current form, consume it first
        if uses_self and player.current_form.symbol in to_remove:
            to_remove[player.current_form.symbol] -= 1
            # Player will transform, so mark this
            player_consumed = True
        else:
            player_consumed = False

        # Remove remaining requirements from inventory
        new_inv = []
        removed = {symbol: 0 for symbol in to_remove.keys()}

        for item in player.inventory:
            if hasattr(item, 'molecule'):
                new_inv.append(item)       # radioactive items are never reactants here, so keep them
                continue
            if item.symbol in to_remove and removed[item.symbol] < to_remove[item.symbol]:
                removed[item.symbol] += 1  # consumed by the reaction
            else:
                new_inv.append(item)

        player.inventory = new_inv
        return player_consumed

    # Consume the reactants
    player_was_consumed = consume_reactants(requirements, uses_self)

    # Add products
    first_product = True
    for product_symbol, count in products:
        for i in range(count):
            # Find the molecule key for this symbol
            product_mol = None
            if product_symbol != 'energy' and product_symbol != 'Si':
                for key, mol in MOLECULES.items():
                    if key == product_symbol:
                        import copy
                        product_mol = copy.deepcopy(mol)
                        break
            elif product_symbol == 'energy':
                for i in range(count): 
                    player.energy += 1
                    break
            elif product_symbol == 'Si':
                for i in range(count):
                    player.silicon_atoms += 1
                    break

            if product_mol:
                if player_was_consumed and first_product:
                    # Player transforms into first product
                    player.change_form(product_mol)
                    if product_mol.symbol in REQUIRED_MOLECULES and product_mol.symbol not in player.collected_molecules:
                        player.collected_molecules.add(product_mol.symbol)
                        print()
                        print("\n" + "─" * 50)
                        print(f"🎉 CONGRATULATIONS!")
                        print("─" * 50)
                        print_formatted(f"You have successfully created your first {product_mol.name} molecule. You are one step closer to creating life", 50)
                        has_won, missing = check_win_condition(player)
                        if has_won:
                            print("\n" + "=" * 50)
                            print("⚠️  ALL MOLECULES COLLECTED! ⚠️ ")
                            print("=" * 50)
                            print("\nType 'ascend' when you're ready to create life!")
                    first_product = False
                    player_was_consumed = False  # Only transform once
                else:
                    # Add to inventory
                    player.add_to_inventory(product_mol, announce=True)
                    if product_mol.symbol == 'C₆H₁₂O₆' and 'C₆H₁₂O₆' not in player.collected_molecules:
                        print("\n" + "─" * 50)
                        print(f"🎉 CONGRATULATIONS!")
                        print("─" * 50)
                        print_formatted(f"You have successfully created your first {product_mol.name} molecule. You are one step closer to creating life", 50)
                        time.sleep(0.5)
                        clear_screen()
                        print_formatted(f"\n You feel a force that pulls you away from your current location.")
                        time.sleep(0.5)
                        player.location = 'Forest_Clearing'
                        print_formatted(f"\nYour core becomes heavier. Protons and Neutrons gather around you. Electrons follow. Hydrogens gather, bonds form. You are now Methane.")
                        player.visited_locations.add('Forest_Clearing')
                        import copy
                        player.current_form = copy.deepcopy(MOLECULES['CH4'])                        
                        player.collected_molecules.add('C₆H₁₂O₆')
                        time.sleep(1)
                        clear_screen()
                        show_location(player)
                    elif product_mol.symbol in REQUIRED_MOLECULES and product_mol.symbol not in player.collected_molecules:
                        player.collected_molecules.add(product_mol.symbol)
                        print()
                        print("\n" + "─" * 50)
                        print(f"🎉 CONGRATULATIONS!")
                        print("─" * 50)
                        print_formatted(f"You have successfully created your first {product_mol.name} molecule. You are one step closer to creating life", 50)
                        has_won, missing = check_win_condition(player)
                        if has_won:
                            print("\n" + "=" * 50)
                            print("⚠️  ALL MOLECULES COLLECTED! ⚠️ ")
                            print("=" * 50)
                            print("\nType 'ascend' when you're ready to create life!")

    # Print reaction result
    if "Break H₂ bond → 2H atoms" in reaction_name:
        print("\n" + "─" * 50)
        print("⚡The bond breaks!")
        print("─" * 50)
    elif "Form a H₂ bond" in reaction_name:
        print("\n" + "─" * 50)
        print("🔥 You've formed HYDROGEN!") 
        print("   The reaction releases energy")
        print("─" * 50)
    elif "2H₂ + O₂ → 2H₂O" in reaction_name:
        print("\n" + "─" * 50)
        print("🔥 COMBUSTION! The reaction releases energy") 
        print("─" * 50)
        if player.location == 'Oxygen_Chamber' and WORLD[player.location]['hidden_exits'] != {}:
            player.reveal_hidden_exit = True
            print("\n" + "⭐ The flame of the combustion lights up") 
            print("   the chamber´s ceiling.")
            print("   You can make out a very narrow entrance.")
            discover_hidden_exits(player)
        elif player.location == 'Deep_Forest' and WORLD[player.location]['hidden_exits'] != {}:
            player.reveal_hidden_exit = True
            print("\n" + "⭐ The flame of the combustion lights up") 
            print("   the forest.") 
            print("   You can now see the exits.")
            discover_hidden_exits(player)
    elif "C + O₂ → CO₂ (combustion)" in reaction_name:
        print("\n" + "─" * 50)
        print("🔥 COMBUSTION! Carbon burns.") 
        print("   The reaction releases energy")
        print("─" * 50)
        if player.location == 'Oxygen_Chamber' and WORLD[player.location]['hidden_exits'] != {}:
            player.reveal_hidden_exit = True
            print("\n" + "⭐ The flame of the combustion lights up") 
            print("   the chamber´s ceiling.") 
            print("   You can make out a very narrow entrance.")
            discover_hidden_exits(player)
        elif player.location == 'Deep_Forest' and WORLD[player.location]['hidden_exits'] != {}:
            player.reveal_hidden_exit = True
            print("\n" + "⭐ The flame of the combustion lights up") 
            print("the forest.")           
            print("   You can now see the exits.")
            discover_hidden_exits(player)
    elif "6CO₂ + 6H₂O -> C₆H₁₂O₆ + 6O₂ (Photosynthesis)" in reaction_name:
        print()
    elif "Ribose Synthesis" in reaction_name:
        print("\n" + "─" * 50)
        print(f"🧪 RIBOSE SYNTHESIS")
        print("─" * 50)
        print("You have synthesized Ribose.") 
        print("Now you need to find a way to deoxidize it.")
    elif "Methylation of Uracil" in reaction_name:
        print("\n" + "─" * 50)
        print("🧬 METHYLATION REACTION!")
        print("─" * 50)
        print("Thymine forms - the DNA base that replaces uracil!")
        print("This is how DNA differs from RNA.")
    elif "Adenine + Ribose → Adenosine" in reaction_name:
        print("\n" + "─" * 50)
        print("🧬 NUCLEOSIDE FORMATION!")
        print("─" * 50)
        print("Adenine and ribose combine to form adenosine!")
        print("This is the first step toward ATP synthesis.")
    elif "first phosphorylation" in reaction_name:
        print("\n" + "─" * 50)
        print("⚡ FIRST PHOSPHORYLATION!")
        print("─" * 50)
        print("One phosphate group attached - AMP formed!")
        print("Two more phosphates needed for ATP.")
    elif "second phosphorylation" in reaction_name:
        print("\n" + "─" * 50)
        print("⚡ SECOND PHOSPHORYLATION!")
        print("─" * 50)
        print("Two phosphate groups attached - ADP formed!")
        print("One more phosphate needed for ATP.")
    elif "third phosphorylation" in reaction_name:
        print("\n" + "─" * 50)
        print("⚡⚡⚡ FINAL PHOSPHORYLATION!")
        print("─" * 50)
        print("Three phosphate groups attached - ATP COMPLETE!")
        print("You've created the universal energy currency of life!")
    elif "Produce Silicon" in reaction_name:
        print("\n" + "─" * 50)
        print(f"💎 SILICON ATOM ACQUIRED!")
        print("─" * 50)
        print(f"   Silicon atoms: {player.silicon_atoms}")
        print(f"   💻 Type 'python.help()' to see available commands")
    elif "Synthesize Kryptondifluoride" in reaction_name and 'KrF₂' not in player.optional_molecules:
        print("\n" + "─" * 50)
        print(f"🎉 JUST FOR FUN")
        print("─" * 50)
        print("You created a noble gas compound!")
        player.optional_molecules.add('KrF₂')
    elif "Form Hydrogen Fluoride" in reaction_name and 'HF' not in player.optional_molecules:
        print("\n" + "─" * 50)
        print(f"🎉 JUST FOR FUN")
        print("─" * 50)
        print("You created Hydrogenfluoride, one of the most nasty acids!")
        player.optional_molecules.add('HF')
    elif "Synthesize Chromiumacetate" in reaction_name and 'Chromiumacetate' not in player.optional_molecules:
        print("\n" + "─" * 50)
        print(f"🎉 JUST FOR FUN")
        print("─" * 50)
        print("You created a 4-fold metal bond! How exquisite!")
        player.optional_molecules.add('Chromiumacetate')
    elif "Form Ozone" in reaction_name and 'O₃' not in player.optional_molecules:
        print("\n" + "─" * 50)
        print(f"🎉 JUST FOR FUN")
        print("─" * 50)      
        print("You generated Ozone!")
        player.optional_molecules.add('O₃')
    else:
        print("\n" + "─" * 50)
        print(f"🧪 REACTION SUCCESSFUL!")
        print("─" * 50)

def get_fusion_reactions(player):
    """Get available nuclear fusion reactions"""
    fusion_reactions = []
    # Create a "virtual inventory" that includes the player's current form
    all_available = [item.symbol if not hasattr(item, 'molecule') else item.molecule.symbol for item in player.inventory]
    #all_available.append(player.current_form.symbol)

    def count_available(symbol):
        return all_available.count(symbol)
    
    # Deuterium-Deuterium fusion: 2H-2 -> He-3 + n (neutron ignored, produces He-3)
    if count_available('H-2') >= 2 and player.energy >= 10:
        uses_self = (player.current_form.symbol == 'H-2')
        fusion_reactions.append(("D-D Fusion: 2H-2 → He-3 + energy",
                                {'H-2': 2, 'energy': 10},
                                [('He-3', 1)],
                                15,  # Energy released
                                uses_self))
    
    # Deuterium-Tritium fusion: H-2 + H-3 -> He-4 + n (produces He-4 + energy)
    if count_available('H-2') >= 1 and count_available('H-3') >= 1 and player.energy >= 8:
        uses_self = (player.current_form.symbol in ['H-2', 'H-3'])
        fusion_reactions.append(("D-T Fusion: H-2 + H-3 → He + energy",
                                {'H-2': 1, 'H-3': 1, 'energy': 8},
                                [('He', 1)],
                                12,  # Energy released
                                uses_self))
    
    # Deuterium-Helium-3 fusion: H-2 + He-3 -> He-4 + H
    if count_available('H-2') >= 1 and count_available('He-3') >= 1 and player.energy >= 12:
        uses_self = (player.current_form.symbol in ['H-2', 'He-3'])
        fusion_reactions.append(("D-He3 Fusion: H-2 + He-3 → He + H",
                                {'H-2': 1, 'He-3': 1, 'energy': 12},
                                [('He', 1), ('H', 1)],
                                22,  # Energy released
                                uses_self))
    
    # Helium-3 fusion: 2He-3 -> He-4 + 2H
    if count_available('He-3') >= 2 and player.energy >= 15:
        uses_self = (player.current_form.symbol == 'He-3')
        fusion_reactions.append(("He3-He3 Fusion: 2He-3 → He + 2H",
                                {'He-3': 2, 'energy': 15},
                                [('He', 1), ('H', 2)],
                                20,  # Energy released
                                uses_self))
    
    # Triple-alpha process (helium burning): 3He-4 -> C
    if count_available('He') >= 3 and player.energy >= 20:
        uses_self = (player.current_form.symbol == 'He')
        fusion_reactions.append(("Triple-Alpha: 3He → C (carbon)",
                                {'He': 3, 'energy': 20},
                                [('C', 1)],
                                35,  # Energy released
                                uses_self))

    # Proton-Boron-Reaction: B-11 + p  -> 3He-4
    if count_available('B') >= 1 and count_available('H⁺') >= 1 and player.energy >= 15:
        uses_self = (player.current_form.symbol == 'He')
        fusion_reactions.append(("Boron-Proton: B + H⁺ → 3He",
                                 {'B': 1, 'H⁺': 1, 'energy': 15},
                                [('He', 3)],
                                24,  # Energy released
                                uses_self))
    
    return fusion_reactions

def show_fusion_reactions(player):
    """Display available fusion reactions"""
    print("\n" + "═" * 70)
    print("⚛️  NUCLEAR FUSION REACTIONS")
    print("═" * 70)
    
    reactions = get_fusion_reactions(player)
    if reactions:
        print(f"✨ {len(reactions)} fusion reaction(s) available:\n")
        for i, (name, req, products, energy_released, uses_self) in enumerate(reactions, 1):
            req_str = ", ".join([f"{count} {symbol}" for symbol, count in req.items()])
            products_str = ", ".join([f"{count}×{symbol}" for symbol, count in products])
            print(f"  ⚛️  {i}. {name}")
            print(f"     Requires: {req_str}")
            print(f"     Produces: {products_str}")
            print(f"     🔥 Releases: +{energy_released} energy")
            print()
    else:
        print("\n❌ No fusion reactions available.")
        print("\n💡 Hint: Fusion requires specific isotopes and high energy!")
    print("═" * 70)

def perform_fusion(player, fusion_index):
    """Execute a nuclear fusion reaction"""
    reactions = get_fusion_reactions(player)
    if fusion_index < 1 or fusion_index > len(reactions):
        print("Invalid fusion reaction number.")
        return False
    
    reaction_name, requirements, products, energy_released, uses_self = reactions[fusion_index - 1]
    
    # Helper function to consume reactants
    def consume_reactants(requirements, uses_self):
        # Handle energy separately
        if 'energy' in requirements:
            player.energy -= requirements['energy']
        
        # Create a list of what we need to remove
        to_remove = {}
        for symbol, count in requirements.items():
            if symbol != 'energy':
                to_remove[symbol] = count
        
        # If reaction uses player's current form, consume it first
        player_consumed = False
        if uses_self and player.current_form.symbol in to_remove:
            to_remove[player.current_form.symbol] -= 1
            player_consumed = True
        
        # Remove remaining requirements from inventory
        new_inv = []
        removed = {symbol: 0 for symbol in to_remove.keys()}
        
        for item in player.inventory:
                # Handle both regular molecules and radioactive items
            item_symbol = item.molecule.symbol if hasattr(item, 'molecule') else item.symbol
            
            if item_symbol in to_remove and removed[item_symbol] < to_remove[item_symbol]:
                removed[item_symbol] += 1
                # Cancel decay timer if radioactive
                if hasattr(item, 'item_id') and item.item_id in player.decay_timers:
                    item.cancel_timer()
                    del player.decay_timers[item.item_id]
                # Don't add to new_inv (consumed)
            else:
                new_inv.append(item)
        
        player.inventory = new_inv
        return player_consumed
    
    # Consume the reactants
    player_was_consumed = consume_reactants(requirements, uses_self)
    
    # Add energy released
    player.energy += energy_released
    
    # Add products
    first_product = True
    for product_symbol, count in products:
        for i in range(count):
            # Find the molecule for this symbol
            product_mol = None
            for key, mol in MOLECULES.items():
                if key == product_symbol:
                    product_mol = mol
                    break
            
            if product_mol:
                if player_was_consumed and first_product:
                    # Player transforms into first product
                    player.change_form(product_mol)
                    first_product = False
                    player_was_consumed = False
                else:
                    # Add to inventory
                    # Check if radioactive
                    if 'radioactive' in product_mol.properties:
                        radioactive_item = RadioactiveItem(product_mol, player.next_item_id, player)
                        player.next_item_id += 1
                        radioactive_item.start_decay_timer()
                        player.inventory.append(radioactive_item)
                        player.decay_timers[radioactive_item.item_id] = radioactive_item
                        print(f"\n[Created: {product_mol.name} ({product_mol.symbol})] ☢️")
                    else:
                        player.add_to_inventory(product_mol)
    
    # Print reaction result
    print("\n" + "─" * 50)
    print(f"\n⚛️ 🔥 FUSION COMPLETE: {reaction_name}")
    print(f"   Energy released: +{energy_released} ⚡")
    print("─" * 50)
    return True

def collect_item(player, item_name):
    """Collect an item from the current location"""
    loc = WORLD[player.location]
    
    # Handle 'collect all'
    if item_name in ['All', 'all']:
        if not loc['items']:
            print("\n❌ There are no items here to collect.")
            return
        items_collected = []
        energy_collected = 0
        print("\n🔄 Collecting all items...")
        time.sleep(0.3)
        items_to_collect = loc['items'].copy()
        for item in items_to_collect:
            if item == 'energy':
                player.energy += 1
                energy_collected += 1
                loc['items'].remove('energy')
            elif item in MOLECULES:
                import copy
                molecule = copy.deepcopy(MOLECULES[item])
                if item == 'Si':
                    player.silicon_atoms += 1
                    loc['items'].remove(item)
                    items_collected.append(f"💎 {molecule.name}")
                elif item == 'StrangeMatter':
                    print("\n⚠️  Strange Matter can only be picked up individually.")
                    continue
                elif 'radioactive' in molecule.properties:
                    radioactive_item = RadioactiveItem(molecule, player.next_item_id, player)
                    player.next_item_id += 1
                    radioactive_item.start_decay_timer()
                    player.inventory.append(radioactive_item)
                    player.decay_timers[radioactive_item.item_id] = radioactive_item
                    loc['items'].remove(item)
                    items_collected.append(f"☢️   {molecule.name}")
                else:
                    player.add_to_inventory(molecule)
                    if molecule.symbol in REQUIRED_MOLECULES and molecule.symbol not in player.collected_molecules:
                        player.collected_molecules.add(molecule.symbol)
                        print(f"\n🎉 KEY MOLECULE FOUND: {molecule.name} ({molecule.symbol})")
                        has_won, missing = check_win_condition(player)
                        if has_won:
                            print("\n" + "=" * 50)
                            print("⚠️  ALL KEY MOLECULES COLLECTED! ⚠️ ")
                            print("=" * 50)
                            print("\nType 'ascend' when you're ready to create life!")
                    loc['items'].remove(item)
                    items_collected.append(molecule.name)
        # Summary
        print(f"\n✅ Collection complete!")
        if energy_collected > 0:
            print(f"   ⚡ Energy: +{energy_collected}")
        if items_collected:
            print(f"   📦 Items: {', '.join(items_collected)}")
        return

    elif item_name not in loc['items']:
        print(f"\n❌ There is no '{item_name}' here to collect.")
        print(f"💡 Tip: Use 'look' to see what's available")
        return
    
    elif item_name == 'energy':
        player.energy += 1
        print("\n⚡ Energy absorbed!")
        print(f"   Total energy: {player.energy}")
        loc['items'].remove('energy')
        return
    
    elif item_name in MOLECULES:
        import copy
#        molecule = copy.deepcopy(MOLECULES[item_name])
        mol_key = find_molecule(item_name)
        if mol_key:
            molecule = copy.deepcopy(MOLECULES[mol_key])
        else:
            print(f"❌ Unknown molecule: {item_name}")
            return

        if item_name == 'Si':
            player.silicon_atoms += 1
            print(f"\n💎 SILICON ATOM ACQUIRED!")
            print(f"   Silicon atoms: {player.silicon_atoms}")
            print(f"   💻 Type 'python.help()' to see available commands")
            loc['items'].remove(item_name)
            return

        elif item_name == 'StrangeMatter':
            if not 'Deoxyribose' in player.collected_molecules:
                print("\n❌ You feel that it would not be a good idea to pick up this item, yet.")
                print("\n💡 HINT: First create Deoxyribose")
                return
            else:
                print("\n🌀 REALITY BENDS...")
                time.sleep(0.5)
                print("   The room around you fades...")
                time.sleep(0.5)
                print("   You are transported somewhere new!")
                time.sleep(1)
                player.location = 'Cemetery_Gate'
                player.visited_locations.add('Cemetery_Gate')
                import copy
                player.current_form = copy.deepcopy(MOLECULES['H2'])
                show_location(player)
                return

        elif 'radioactive' in molecule.properties:
            radioactive_item = RadioactiveItem(molecule, player.next_item_id, player)
            player.next_item_id += 1
            radioactive_item.start_decay_timer()
            player.inventory.append(radioactive_item)
            player.decay_timers[radioactive_item.item_id] = radioactive_item
            print(f"\n☢️  RADIOACTIVE: {molecule.name} ({molecule.symbol})")
            print(f"   ⚠️  This molecule is unstable!")
        else:
            player.add_to_inventory(molecule)
            print(f"\n📦 ACQUIRED: {molecule.name}")
            if molecule.symbol in REQUIRED_MOLECULES and molecule.symbol not in player.collected_molecules:
                        player.collected_molecules.add(molecule.symbol)
                        print(f"\n🎉 KEY MOLECULE COLLECTED!")
                        print(f"   {molecule.name} ({molecule.symbol})")
                        print(f"   This brings you closer to creating life!")
                        has_won, missing = check_win_condition(player)
                        if has_won:
                            print("\n" + "=" * 50)
                            print("⚠️  ALL KEY MOLECULES COLLECTED! ⚠️ ")
                            print("=" * 50)
                            print("\nType 'ascend' when you're ready to create life!")
        loc['items'].remove(item_name)
    else:
        print(f"\nCannot collect '{item_name}'.")

def drop_item(player, item_name, target=None):
    """Drop an item from inventory into the room or onto an apparatus"""
    if item_name == 'energy':
        print("\n❌ You cannot drop energy!")
        return
    
    # Special handling for silicon atoms
    if item_name == 'Si' or item_name == 'silicon':
        if target and target in WORLD[player.location].get('apparatuses', {}):
            apparatus = WORLD[player.location]['apparatuses'][target]

            # Check if this apparatus accepts silicon
            if apparatus['requires'] == 'Si':
                if player.silicon_atoms < 1:
                    print(f"\n❌ You don't have any silicon atoms!")
                    print(f"   Current silicon atoms: {player.silicon_atoms}")
                    return

                # Consume one silicon atom
                player.silicon_atoms -= 1

                print(f"\n🔧 You place a silicon atom into the {apparatus['name']}.")
                print(f"   Silicon atoms remaining: {player.silicon_atoms}")
                print(f"   The apparatus whirs to life!")

                # Produce result
                produces = apparatus['produces']
                if not isinstance(produces, list):
                    produces = [produces]

                loc = WORLD[player.location]
                for product_key in produces:
                    if product_key in MOLECULES:
                        product = MOLECULES[product_key]
                        loc['items'].append(product_key)
                        print(f"   ✨ The apparatus produces {product.name}! It appears in the room.")
                    elif product_key == 'energy':
                        player.energy += 1
                        print(f"   ✨ The apparatus produces energy!")

                apparatus['contents'] = None  # Reset
                return
            else:
                print(f"\n❌ The {apparatus['name']} doesn't accept silicon atoms.")
                print(f"   It requires: {apparatus['requires']}")
                return
        else:
            print(f"\n❌ You cannot drop silicon atoms on the ground!")
            print(f"   Silicon atoms can only be used with apparatuses.")
            print(f"   Try: put Si on <apparatus_name>")
            return

    # Find item in inventory
    item_to_drop = None
    item_index = None
    
    for i, item in enumerate(player.inventory):
        # Handle both regular molecules and radioactive items
        if hasattr(item, 'molecule'):
            if item.molecule.symbol == item_name:
                item_to_drop = item
                item_index = i
                break
        else:
            if item.symbol == item_name:
                item_to_drop = item
                item_index = i
                break
            elif item_name in MOLECULES and MOLECULES[item_name].symbol == item.symbol:
                item_to_drop = item
                item_index = i
                break
    
    if not item_to_drop:
        print(f"\n❌ You don't have '{item_name}' in your inventory.")
        return
    
    loc = WORLD[player.location]
    
    # Check if dropping onto an apparatus
    if target and target in loc.get('apparatuses', {}):
        apparatus = loc['apparatuses'][target]

        # Get the actual molecule (handle RadioactiveItem wrapper)
        drop_molecule = item_to_drop.molecule if hasattr(item_to_drop, 'molecule') else item_to_drop
        
        # Check if apparatus accepts this item
        required_key = None
        for key, mol in MOLECULES.items():
            if mol.symbol == drop_molecule.symbol:
                required_key = key
                break
        
        if required_key == apparatus['requires']:
            # Cancel decay timer if radioactive
            if hasattr(item_to_drop, 'item_id') and item_to_drop.item_id in player.decay_timers:
                item_to_drop.cancel_timer()
                del player.decay_timers[item_to_drop.item_id]
            
            player.inventory.pop(item_index)
            
            # ===== START GOLD ENHANCEMENT CHECK =====
            # Check if this is a gold enhancement apparatus
            if apparatus.get('enhancement_type') == 'damage':
                apparatus['gold_inserted'] = apparatus.get('gold_inserted', 0) + 1
                gold_needed = apparatus.get('gold_required', 3)

                print("\n" + "─" * 50)
                print(f"🔧 APPARATUS ACTIVATED: {apparatus['name']}")
                print("─" * 50)
                print(f"You place {drop_molecule.name} into the apparatus...")
                print(f"💰 Gold inserted: {apparatus['gold_inserted']}/{gold_needed}")

                if apparatus['gold_inserted'] >= gold_needed:
                    # Enhancement complete!
                    min_boost = apparatus.get('min_damage_boost', 2)
                    max_boost = apparatus.get('max_damage_boost', 5)

                    player.min_damage += min_boost
                    player.max_damage += max_boost

                    print("\n" + "═" * 50)
                    print("✨ ENHANCEMENT COMPLETE! ✨")
                    print("═" * 50)
                    print("The golden energy infuses your molecular structure!")
                    print(f"\n📈 Combat capabilities enhanced:")
                    print(f"   Minimum damage: {player.min_damage - min_boost} → {player.min_damage}")
                    print(f"   Maximum damage: {player.max_damage - max_boost} → {player.max_damage}")
                    print("\n" + "═" * 50)

                    # Reset apparatus
                    apparatus['gold_inserted'] = 0
                else:
                    print(f"⚙️  The apparatus hums... more gold required.")

                # Don't run the normal apparatus logic, we're done
                return
            # ===== END GOLD ENHANCEMENT CHECK =====

            apparatus['contents'] = required_key
            print(f"\n🔧 You place {drop_molecule.name} into the {apparatus['name']}.")
            print(f"   The apparatus whirs to life!")
            
            # Produce result
            produces = apparatus['produces']
            if not isinstance(produces, list):
                produces = [produces]
            for product_key in produces:
                if product_key in MOLECULES:
                    product = MOLECULES[product_key]
                    loc['items'].append(product_key)
                    print(f"   ✨ The apparatus produces {product.name}! It appears in the room.")
                    if player.location == 'Secret_Hideout' and player.current_form.symbol == 'CH₄':
                        import copy
                        player.current_form = copy.deepcopy(MOLECULES['Bromomethane'])
                    elif player.location == 'Hut' and player.current_form.symbol == 'C₂H₆':
                        import copy
                        player.current_form = copy.deepcopy(MOLECULES['Bromoethane'])
                    elif player.location == 'Workshop' and player.current_form.symbol == 'C₆H₁₄':
                        import copy
                        player.current_form = copy.deepcopy(MOLECULES['Bromohexane'])
                    elif player.location == 'Organic_Lab_I' and player.current_form.symbol == 'C₈H₁₈':
                        import copy
                        player.current_form = copy.deepcopy(MOLECULES['Bromooctane'])
                    elif player.location == 'Small_Laboratory' and player.current_form.symbol == 'C₁₀H₂₂':
                        import copy
                        player.current_form = copy.deepcopy(MOLECULES['Bromodecane'])
                    else:
                        continue
                elif product_key == 'energy':
                    player.energy += 1
                    print(f"   ✨ The apparatus produces energy")
            
            apparatus['contents'] = None  # Reset
        else:
            print(f"\n❌ The {apparatus['name']} doesn't accept {drop_molecule.name}.")
            print(f"   It requires: {apparatus['requires']}")
        return
    
    # Normal drop into room
    # Get the molecule key to add to room
    drop_molecule = item_to_drop.molecule if hasattr(item_to_drop, 'molecule') else item_to_drop
    molecule_key = None
    for key, mol in MOLECULES.items():
        if mol.symbol == drop_molecule.symbol:
            molecule_key = key
            break
    
    if molecule_key:
        # Cancel decay timer if radioactive
        if hasattr(item_to_drop, 'item_id') and item_to_drop.item_id in player.decay_timers:
            item_to_drop.cancel_timer()
            del player.decay_timers[item_to_drop.item_id]
        
        player.inventory.pop(item_index)
        loc['items'].append(molecule_key)
        print(f"\n📦 You drop {drop_molecule.name} in the room.")
    else:
        print(f"\n❌ Cannot drop that item.")

def transform_state(player, new_state):
    """Transform player's current state (gas/liquid/solid/plasma)"""
    valid_states = ['gas', 'liquid', 'solid', 'plasma']
    if new_state not in valid_states:
        print(f"\nInvalid state. Valid states: {', '.join(valid_states)}")
        return

    current_loc = WORLD[player.location]
    if current_loc['required_state'] is not None:
        print(f"\n🚫 You cannot change state while in {current_loc['name']}!")
        print(f"   This realm requires you to remain in {current_loc['required_state'].upper()} state.")
        print(f"   You must leave this area first.")
        return

    current_mol = player.current_form
    current_state = current_mol.state

    if new_state == current_state:
        print(f"\nYou are already in {current_state.upper()} state.")
        return

    is_metal = 'metal' in current_mol.properties or 'metalloid' in current_mol.properties
    is_alkane = 'alkane' in current_mol.properties
    is_bromine = current_mol.symbol in ('Br₂', 'Br')
    is_low_melting = current_mol.symbol in ('Ga', 'Cs')
    is_mercury = current_mol.symbol == 'Hg'
    is_water = current_mol.symbol == 'H₂O'
    can_sublimate = current_mol.symbol in ['CO₂', 'I₂']

    # Plasma: needs gas + energy
    if new_state == 'plasma':
        if current_state != 'gas':
            print("\n⚠️  You must be in gas state first to ionize into plasma!")
            return
        if is_water:
            print("\n⚠️  You cannot ionize into plasma in your current form.")
            return
        if player.energy < 2:
            print("\n⚠️  Insufficient energy! You need at least 2 energy to ionize into plasma.")
            return
        player.energy -= 2
        print("\n⚡ IONIZATION! Your electrons are stripped away - you become PLASMA!")
        current_mol.state = 'plasma'
        return

    # Plasma cools back to gas
    if current_state == 'plasma':
        if new_state == 'gas':
            print("\n💨 Your electrons recombine - you are a gas again.")
            current_mol.state = 'gas'
        else:
            print("\n⚠️  Plasma can only recombine into a gas first.")
        return

    # Water: gas / liquid / solid freely
    if is_water:
        messages = {
            'solid': "\n❄️  You freeze into ice! Your molecules form a crystalline lattice.",
            'gas': "\n💨 You evaporate into steam! Your molecules move rapidly.",
            'liquid': "\n💧 You return to liquid form - flowing and adaptable.",
        }
        print(messages[new_state])
        current_mol.state = new_state
        return

    # Sublimating molecules: only solid <-> gas
    if can_sublimate:
        if new_state == 'liquid':
            print(f"\n⚠️  {current_mol.name} cannot exist as a liquid at normal conditions!")
            print(f"   It sublimates directly between solid and gas.")
        elif new_state == 'solid' and current_state == 'gas':
            print(f"\n❄️  {current_mol.name} deposits into solid form!")
            current_mol.state = 'solid'
        elif new_state == 'gas' and current_state == 'solid':
            print(f"\n💨 {current_mol.name} sublimates into gas!")
            current_mol.state = 'gas'
        else:
            print(f"\n⚠️  {current_mol.name} can only switch between solid and gas states.")
        return

    # Special low-melting metals (checked BEFORE the generic metal branch)
    if is_low_melting or is_mercury:
        if new_state == 'liquid':
            print(f"\n🔥 You heat up and MELT into liquid {current_mol.name}!")
            current_mol.state = 'liquid'
        elif new_state == 'solid':
            print(f"\n❄️  You cool and solidify into solid {current_mol.name}!")
            current_mol.state = 'solid'
        elif is_mercury:
            print(f"\n💨 {current_mol.name} evaporates and releases toxic vapors!")
            current_mol.state = 'gas'
        else:
            print(f"\n⚠️  {current_mol.name} cannot easily become a gas at normal conditions!")
        return

    # Bromine
    if is_bromine:
        if new_state == 'gas':
            print(f"\n💨 {current_mol.name} evaporates into a pungent brown gas!")
            current_mol.state = 'gas'
        elif new_state == 'liquid':
            print("\n💧 The mist settles and returns to liquid form.")
            current_mol.state = 'liquid'
        else:
            print(f"\n⚠️  {current_mol.name} cannot easily become solid at normal conditions!")
        return

    # Ordinary metals
    if is_metal:
        if new_state == 'liquid':
            if player.energy < 3:
                print(f"\n⚠️  Insufficient energy! Need 3 energy to melt {current_mol.name}.")
                return
            player.energy -= 3
            print(f"\n🔥 You heat up and MELT into liquid {current_mol.name}!")
            current_mol.state = 'liquid'
        elif new_state == 'solid':
            print(f"\n❄️  You cool and solidify into solid {current_mol.name}!")
            current_mol.state = 'solid'
        else:
            print(f"\n⚠️  {current_mol.name} cannot easily become a gas at normal conditions!")
            print(f"   (Would require extreme temperatures)")
        return

    # Alkanes: state is fixed by chain length
    if is_alkane:
        print(f"\n⚠️  Cannot easily transform {current_mol.name} from {current_state} to {new_state}.")
        return

    # Everything else: liquid <-> solid only
    if current_state == 'liquid' and new_state == 'solid':
        print(f"\n❄️  {current_mol.name} freezes into a solid!")
        current_mol.state = 'solid'
    elif current_state == 'solid' and new_state == 'liquid':
        if player.energy < 1:
            print(f"\n⚠️  Need 1 energy to melt {current_mol.name}.")
            return
        player.energy -= 1
        print(f"\n🔥 {current_mol.name} melts into a liquid!")
        current_mol.state = 'liquid'
    else:
        print(f"\n⚠️  Cannot easily transform {current_mol.name} from {current_state} to {new_state}.")

def move_player(player, direction):
    """Move player to a new location"""
    loc = WORLD[player.location]
    
    if direction not in loc['exits']:
        print(f"\n🚫 You cannot go {direction} from here.")
        print(f"💡 Use 'look' to see available exits")
        return
    
    next_loc_key = loc['exits'][direction]
    next_loc = WORLD[next_loc_key]

    if direction == 'up' and player.current_form.state not in ['gas', 'plasma'] and player.current_form.state != next_loc['required_state'] and player.current_form.state != 'solid':
        print(f"\n🚫 You cannot move upward!")
        print(f"   Only gases and plasmas can rise.")
        print(f"   Your current state: {player.current_form.state.upper()}")
        print(f"   💡 Hint: Transform to gas or plasma state first.")
        return

    # Check if player's state allows entry
    if next_loc['required_state'] and player.current_form.state != next_loc['required_state']:
        print(f"\n🚫 You cannot enter {next_loc['name']}!")
        print(f"   Required state: {next_loc['required_state'].upper()}")
        print(f"   Your current state: {player.current_form.state.upper()}")
        if next_loc['required_state'] == 'liquid':
            print(f"   💡 Tip: Water and longer alkane chains can easily become liquid")
        elif next_loc['required_state'] == 'gas':
            print(f"   💡 Tip: Most molecules can transform to gas")
        elif next_loc['required_state'] == 'solid':
            print(f"   💡 Tip: Freeze or solidify your current form")
        elif next_loc['required_state'] == 'plasma':
            print(f"   💡 Tip: Ionize a gas form (costs 2 energy)")
        return
    
    # Special location triggers
    if next_loc_key == 'Long_Hallway1' and player.location == 'Long_Hallway3' and next_loc['hidden_exits'] != {}:
        player.location = next_loc_key
        player.visited_locations.add(next_loc_key)
        clear_screen()
        movement_verbs = {
            'gas': '💨 drifting',
            'liquid': '💧 flowing',
            'solid': '🧊 moving',
            'plasma': '⚡ surging'
        }
        verb = movement_verbs.get(player.current_form.state, 'moving')
        print(f"\n➡️  You are {verb} {direction}...")
        time.sleep(0.5)
        print("\n🔓 A hidden passage unlocks as you approach!")
        player.reveal_hidden_exit = True
        discover_hidden_exits(player)
        player.reveal_hidden_exit = False
        show_location(player)

    elif next_loc_key == 'Carbondioxide_Cavern' and player.location == 'Western_Wall_Room' and next_loc['hidden_exits'] != {}:
        player.location = next_loc_key
        player.visited_locations.add(next_loc_key)
        clear_screen()
        movement_verbs = {
            'gas': '💨 drifting',
            'liquid': '💧 flowing',
            'solid': '🧊 moving',
            'plasma': '⚡ surging'
        }
        verb = movement_verbs.get(player.current_form.state, 'moving')
        print(f"\n➡️  You are {verb} {direction}...")
        time.sleep(0.5)
        print("\n🔓 A hidden passage unlocks as you approach!")
        player.reveal_hidden_exit = True
        discover_hidden_exits(player)
        player.reveal_hidden_exit = False
        show_location(player)
    
    # Normal Movement
    else:
        player.location = next_loc_key
        player.visited_locations.add(next_loc_key)
        player.reveal_hidden_exit = False
        clear_screen()
        movement_verbs = {
            'gas': '💨 drifting',
            'liquid': '💧 flowing',
            'solid': '🧊 moving',
            'plasma': '⚡ surging'
        }
        verb = movement_verbs.get(player.current_form.state, 'moving') 
        print(f"\n➡️  You are {verb} {direction}...")
        time.sleep(0.4)
        show_location(player)

def check_win_condition(player):
    """Check if player has collected all required molecules for life"""
    collected = player.collected_molecules
    required = REQUIRED_MOLECULES
    
    missing = required - collected
    
    if not missing:
        return True, []
    else:
        return False, sorted(missing)

def show_progress_to_life(player):
    """Show progress toward creating life"""
    has_won, missing = check_win_condition(player)
    
    collected = player.collected_molecules & REQUIRED_MOLECULES
    total = len(REQUIRED_MOLECULES)
    collected_count = len(collected)
    percentage = (collected_count / total) * 100
    
    print("\n" + "═" * 70)
    print(" " * 20 + "🧬 PATH TO LIFE 🧬")
    print("═" * 70)
    
    # Progress bar
    bar_length = 50
    filled = int(bar_length * collected_count / total)
    bar = '█' * filled + '░' * (bar_length - filled)
    print(f"\nProgress: {collected_count}/{total} molecules ({percentage:.1f}%)")
    print(f"[{bar}]")

    if percentage >= 100:
        print("\n🎉 COMPLETE! You have all the building blocks of life!")
        print("✨ Type 'ascend' when you're ready to create life!")
    elif percentage >= 50:
        print("\n🔬 Halfway there! Keep collecting molecules!")
    elif percentage >= 25:
        print("\n🌱 Good start! You're making progress!")
    else:
        print("\n Just beginning your journey!")
    
    # Organize by category
    categories = {
        '💧 Basic': ['H₂O'],
        '🍬 Sugars': ['C₆H₁₂O₆', 'Deoxyribose'],
        '⚡ Energy': ['ATP'],
        '🧬 DNA Bases': ['Adenine', 'Guanine', 'Cytosine', 'Thymine'],
        '🌿 Pigments': ['Chlorophyll-a', 'Heme'],
        '🧪 Metabolism': ['Urea'],
        '🧫 Membrane': ['POPC'],
        '🧬 Amino Acids': [
            'Glycine', 'Alanine', 'Valine', 'Leucine', 'Isoleucine',
            'Proline', 'Phenylalanine', 'Tryptophan', 'Tyrosine',
            'Serine', 'Threonine', 'Cysteine', 'Methionine',
            'Asparagine', 'Glutamine', 'Aspartate', 'Glutamate',
            'Lysine', 'Arginine', 'Histidine'
        ]
    }
    
    print("\n📋 DETAILED PROGRESS:\n")
    
    for category, symbols in categories.items():
        category_collected = sum(1 for s in symbols if s in collected)
        category_total = len(symbols)
        category_percent = (category_collected / category_total) * 100
        
        # Category header with progress
        status = "✓" if category_collected == category_total else f"{category_collected}/{category_total}"
        print(f"{category} [{status}]")
        
        # Show items in this category
        for symbol in symbols:
            if symbol in collected:
                # Find molecule name
                mol_name = symbol
                for key, mol in MOLECULES.items():
                    if mol.symbol == symbol:
                        mol_name = mol.name
                        break
                print(f"  ✓ {mol_name} ({symbol})")
            # Only show missing if category is started
            elif category_collected > 0:
                mol_name = symbol
                for key, mol in MOLECULES.items():
                    if mol.symbol == symbol:
                        mol_name = mol.name
                        break
                print(f"  ☐ {mol_name} ({symbol})")
        print()
    
    print("═" * 70)

    return has_won

def play_ending_animation(player):
    """Play the ending animation when life is created"""
    import time
    import os

    def slow_print_center(text, delay=0.05):
        """Print centered text with delay"""
        padding = (70 - len(text)) // 2
        print(" " * padding + text)
        time.sleep(delay)

    def print_center(text):
        padding = (70 - len(text)) // 2
        print(" " * padding + text)

    clear_screen()

    print("\n" * 3)
    time.sleep(2)
    slow_print_center("=" * 60, 0)
    slow_print_center("YOU HAVE GATHERED THE BUILDING BLOCKS OF LIFE", 0.8)
    slow_print_center("=" * 60, 0)
    time.sleep(1.5)

    # Show collected molecules
    print("\n")
    slow_print_center("THE MOLECULES CONVERGE", 0.5)
    print("\n")
    time.sleep(0.5)

    categories = {
        'BASIC': ['H₂O'],
        'SUGARS': ['C₆H₁₂O₆', 'Deoxyribose'],
        'ENERGY': ['ATP'],
        'DNA BASES': ['Adenine', 'Guanine', 'Cytosine', 'Thymine'],
        'PIGMENTS': ['Chlorophyll-a', 'Heme'],
        'METABOLISM': ['Urea'],
        'MEMBRANE': ['POPC'],
        'AMINO ACIDS': [
            'Glycine', 'Alanine', 'Valine', 'Leucine', 'Isoleucine',
            'Proline', 'Phenylalanine', 'Tryptophan', 'Tyrosine',
            'Serine', 'Threonine', 'Cysteine', 'Methionine',
            'Asparagine', 'Glutamine', 'Aspartate', 'Glutamate',
            'Lysine', 'Arginine', 'Histidine'
        ]
    }

    for category, molecules in categories.items():
        slow_print_center(category, 0.3)
        for mol_symbol in molecules:
            if mol_symbol in player.collected_molecules:
                mol_name = ""
                for key, mol in MOLECULES.items():
                    if mol.symbol == mol_symbol:
                        mol_name = mol.name
                        break
                slow_print_center(f"{mol_name}", 0.2)
        print()

    time.sleep(2)
    clear_screen()

    # DNA forming
    print("\n" * 3)
    slow_print_center("THE BASES PAIR", 1)
    print("\n" * 2)

    dna_helix = [
        "       A=T",
        "      ╱ ╱ ",
        "     G≡C  ",
        "    ╱ ╱   ",
        "   T=A    ",
        "  ╱ ╱     ",
        " C≡G      ",
        "╱ ╱       ",
    ]

    for line in dna_helix:
        print_center(line)
        time.sleep(0.3)

    print("\n" * 2)
    time.sleep(2)
    slow_print_center("THE DOUBLE HELIX FORMS", 1)
    time.sleep(2)
    clear_screen()

    # Cell forming
    print("\n" * 3)
    slow_print_center("PROTEINS FOLD", 1)
    print("\n" * 2)

    protein = [
        "┌─────┐    ┌─────┐    ┌─────┐    ┌─────┐ ",
        "│ GLY │════│ ALA │════│ VAL │════│ LEU │═",
        "└──┬──┘    └─────┘    └─────┘    └─────┘ ",
        "   │                                     ",
        "   ✦                                     ",
        "   │                                     ",
        "┌──┴──┐    ┌─────┐    ┌─────┐    ┌─────┐ ",
        "│ SER │════│ THR │════│ CYS │════│ MET │═",
        "└─────┘    └─────┘    └─────┘    └─────┘ ",
    ]

    for line in protein:
        print_center(line)
        time.sleep(0.2)

    time.sleep(3)
    clear_screen()
    
    print("\n" * 3)
    slow_print_center("THE FIRST CELL IS BORN", 1)
    print("\n")

    cell = [
        "   ╭─────────────╮   ",
        "  ╱  ___          ╲  ",
        " ╱   DNA     ||    ╲ ",
        "│    ---     ||     │",
        "│            ||     │",
        "│                   │",
        " ╲         ATP     ╱ ",
        "  ╲               ╱  ",
        "   ╰─────────────╯   ",
    ]

    for line in cell:
        print_center(line)
        time.sleep(0.2)

    print("\n" * 2)
    time.sleep(2)
    time.sleep(2)
    clear_screen()

    print("\n" * 3)
    slow_print_center("THE CELL DIVIDES", 1)
    print("\n")

    cells_dividing = [
        "╭────╮     ╭────╮╭────╮",
        "│ ** │  →  │ *  ││  * │",
        "╰────╯     ╰────╯╰────╯",
    ]
    
    for line in cells_dividing:
        print_center(line)
        time.sleep(0.2)

    print("\n" * 2)
    time.sleep(1.5)
    slow_print_center("MULTIPLIES", 1)
    time.sleep(1)
    slow_print_center("GROWS", 1)
    time.sleep(1)
    slow_print_center("EVOLVES", 1)
    time.sleep(1.5)
    clear_screen()

    # Evolution stages
    print("\n" * 2)
    slow_print_center("MILLIONS OF YEARS PASS", 1.5)
    time.sleep(1)
    print("\n" * 2)
    
    evolution_stages = [
        ("Simple Organisms", "🦠"),
        ("Complex Cells", "🧫"),
        ("Multicellular Life", "🌱"),
        ("Marine Life", "🐟"),
        ("Land Creatures", "🦎"),
        ("Mammals", "🐺"),
        ("Primates", "🐵"),
        ("Humans", "🧍")
    ]
    
    for stage, emoji in evolution_stages:
        print_center(f"{emoji}  {stage}")
        time.sleep(0.4)
    time.sleep(2)

    # Final message
    clear_screen()
    print("\n" * 3)

    finale = [
        "╔══════════════════════════════════════════════════════════════════╗",
        "║                                                                  ║",
        "║          FROM SIMPLE HYDROGEN TO HUMAN CONSCIOUSNESS             ║",
        "║                                                                  ║",
        "║                  YOU HAVE CREATED LIFE ITSELF                    ║",
        "║                                                                  ║",
        "║                        CONGRATULATIONS!                          ║",
        "║                                                                  ║",
        "╚══════════════════════════════════════════════════════════════════╝",
    ]

    for line in finale:
        print_center(line)
        time.sleep(0.3)

    print("\n" * 2)
    print("═" * 70)
    print(" " * 25 + "📊 YOUR JOURNEY 📊")
    print("═" * 70)
    print()
    # Calculate statistics
    total_rooms = len(WORLD)
    visited_rooms = len(player.visited_locations)
    exploration_percent = (visited_rooms / total_rooms) * 100
    
    total_molecules = len(REQUIRED_MOLECULES)
    collected_molecules = len(player.collected_molecules & REQUIRED_MOLECULES)
    molecules_percent = (collected_molecules / total_molecules) * 100
    
    just_for_fun = len(JUST_FOR_FUN)
    optional_molecules = len(player.optional_molecules)

    total_commands = len(PYTHON_COMMANDS)
    discovered_commands = len(player.discovered_commands)
    
    unlocked_achievements = [name for name, data in ACHIEVEMENTS.items() if data['unlocked']]
    total_achievements = len(ACHIEVEMENTS)

    # Display stats with some flair
    stats = [
        ("Molecules Collected", f"{collected_molecules}/{total_molecules}   ({molecules_percent:.1f}%)", "🧬"),
        (" World Explored", f" {visited_rooms}/{total_rooms} ({exploration_percent:.1f}%)", "🗺️"),
        ("Energy Accumulated", f"{player.energy}", "⚡"),
        ("Enemies Defeated", f"{len(player.rooms_cleared)}", "⚔️ "),
        ("Python Commands", f"{discovered_commands}/{total_commands}", "💻"),
        ("Silicon Atoms", f"{player.silicon_atoms}", "💎"),
        ("Achievements Unlocked", f"{len(unlocked_achievements)}/{len(ACHIEVEMENTS)}", "🏆"),
        ("Secret Molecules", f"{optional_molecules}/{just_for_fun}", "🧬"),
    ]
    
    for stat_name, stat_value, emoji in stats:
        print(f"{emoji}        {stat_name:25s}  {stat_value}")
        time.sleep(0.3)
    
    print()
    
    # Grade the performance
    print("═" * 70)
    print(" " * 25 + "🏆 FINAL GRADE 🏆")
    print("═" * 70)
    print()

    score = (
        (collected_molecules / total_molecules) * 40 +
        (visited_rooms / total_rooms) * 30 +
        (discovered_commands / total_commands) * 10 +
        (len(player.rooms_cleared) / 25) * 10 +
        (len(unlocked_achievements) / total_achievements) * 10
    )

    if score >= 100:
        grade = "S - Molecular Master!"
        print(f"   {grade}")
        print("   You've achieved perfection! Every molecule, every corner explored.")
    elif score >= 85:
        grade = "A - Excellent Chemist!"
        print(f"   {grade}")
        print("   Outstanding work! You've mastered the molecular world.")
    elif score >= 75:
        grade = "B - Skilled Explorer!"
        print(f"   {grade}")
        print("   Great job! You've completed the main journey.")
    else:
        grade = "C - Life Creator!"
        print(f"   {grade}")
        print("   You did it! Life has been created!")

    print()
    print("═" * 70)

    time.sleep(2)

    # Credits
    print("\n" * 2)
    print("═" * 70)
    print(" " * 28 + "🎬 CREDITS 🎬")
    print("═" * 70)
    print()

    credits = [
        ("Game Design & Programming", "Leon Völcker"),
        ("Playtesting", "Kira"),
        ("Chemical Reactions", "Inspired by real chemistry"),
        ("Special Thanks", "Petra, Martin, Killian"),
        ("              ", "and all of my supportive family <3"),
        ("Powered By", "Python"),
    ]

    for role, name in credits:
        if role:
            print(f"   {role:30s} {name}")
        else:
            print()
        time.sleep(0.5)

    print()
    print("═" * 70)
    print("═" * 70)
    print()

    slow_print_center("Thank you for playing MOLECULAR ODYSSEY!", 1)
    print("\n" * 1)
    print_center("❤️ ")
    print("\n" * 1)

    # Post-game options
    print("═" * 70)
    print("═" * 70)
    print()
    print("   📊 stats     - View detailed statistics")
    print("   🚪 quit      - Exit game")
    print()

    while True:
        choice = input("➤ ").lower().strip()
        if choice == 'stats':
            show_detailed_stats(player)
        elif choice in ['quit', 'exit']:
            print("\n👋 Thank you for playing! See you in the molecular realm!")
            return 'quit'
        else:
            print("❌ Invalid choice. Type 'stats', or 'quit'")

def show_help():
    """Display help information"""
    print("\n" + "═" * 90)
    print("📖 COMMAND REFERENCE")
    print("═" * 90)
    print("""
🗺️  NAVIGATION:
  north, south, east, west, up, down   Move in a direction
  look                                 Examine your location
  map                                  Show the world map

🔬 INTERACTION:
  collect <item>                       Pick up an item (e.g., 'collect O2')
  drop <item>                          Drop an item
  put <item> on <apparatus>            Use an apparatus
  inventory, inv                       View your inventory
  examine                              Search for hidden Python commands

⚗️  CHEMISTRY:
  reactions                            View possible reactions
  react <number>                       Perform a reaction (e.g., 'react 1')
  transform <state>                    Change state (gas/liquid/solid/plasma)

⚛️  NUCLEAR:
  fusion                               View fusion reactions
  fuse <number>                        Perform fusion (e.g., 'fuse 1')

💻 PROGRAMMING:
  python.help()                        Show Python commands
  python.<command>                     Execute Python command

⚔️  COMBAT:
  enemies                              List enemies
  annihilate <number>                  Fight antimatter (e.g., 'annihilate 1')
  attack <number>                      Attack dark matter (e.g., 'attack 1')
  dissolve <number> <molecule>         Dissolve crystals (e.g., 'dissolve 1 HCl')

📊 INFORMATION:
  status                               Show detailed status
  progress                             View progress toward creating life
  quest, quests                        View quest log and objectives
  achievements                         View unlocked achievements
  help, h, ?                           Show this help

💾 GAME MANAGEMENT:
  save                                 Save your game
  clear                                Clear the screen
  quit                                 Exit the game

""")

def show_status(player):
    """Show detailed player status"""
    print("\n" + "═" * 70)
    print("📊 CHARACTER STATUS")
    print("═" * 70)

    # Current form section
    print(f"\n🧬 CURRENT FORM:")
    print(f"   Molecule: {player.current_form.name} ({player.current_form.symbol})")
    print(f"   State: {player.current_form.state.upper()}")
    print(f"   Mass: {player.current_form.mass} amu")

    # Energy display
    print(f"\n⚡ ENERGY:")
    if player.energy == 0:
        print(f"   None ⚠️ ")
    elif player.energy <= 10:
        print(f"   {'⚡' * player.energy} ({player.energy})")
    else:
        print(f"   ⚡ × {player.energy}")

    # Resources
    print(f"\n💎 RESOURCES:")
    print(f"   Silicon atoms: {player.silicon_atoms}")
    if player.silicon_atoms > 0:
        print(f"   💡 Use 'python.help()' to see available commands")

    # Combat stats
    print(f"\n⚔️  COMBAT:")
    print(f"   Damage range: {player.min_damage}-{player.max_damage}")
    base_damage = 1
    base_max = 10
    if player.min_damage > base_damage or player.max_damage > base_max:
        print(f"   ✨ Enhanced! (Base: {base_damage}-{base_max})")

    # Location
    print(f"\n📍 LOCATION:")
    print(f"   {WORLD[player.location]['name']}")
    current_loc = WORLD[player.location]
    if current_loc.get('required_state'):
        print(f"   ⚠️  Requires {current_loc['required_state']} state")

    # Properties
    if player.current_form.properties:
        print(f"\n✨ PROPERTIES:")
        for prop in player.current_form.properties:
            print(f"   • {prop}")

    # Progress
    print(f"\n🎯 PROGRESS:")
    collected_required = len(player.collected_molecules & REQUIRED_MOLECULES)
    total_required = len(REQUIRED_MOLECULES)
    percentage = (collected_required / total_required) * 100

    print(f"   Key molecules: {collected_required}/{total_required} ({percentage:.1f}%)")
    print(f"   Locations discovered: {len(player.visited_locations)}/{len(WORLD)}")
    print(f"   Rooms cleared: {len(player.rooms_cleared)}")

    # Progress bar
    bar_length = 30
    filled = int(bar_length * percentage / 100)
    bar = '█' * filled + '░' * (bar_length - filled)
    print(f"   [{bar}]")

    print("═" * 70)

def show_quest_log(player):
    """Show current objectives and progress"""
    print("\n" + "═" * 70)
    print("📜 QUEST LOG")
    print("═" * 70)
    
    # Main quest
    print("\n🎯 MAIN QUEST: Create Life")
    collected = len(player.collected_molecules & REQUIRED_MOLECULES)
    total = len(REQUIRED_MOLECULES)
    print(f"   Progress: {collected}/{total} key molecules ({(collected/total*100):.1f}%)")
    
    # Chapter-specific objectives
    print("\n📖 CHAPTER OBJECTIVES:")
    
    # Chapter I: Water and Glucose
    if 'H₂O' not in player.collected_molecules:
        print("   ☐ Chapter I: Create water (H₂ + O₂)")
    elif 'C₆H₁₂O₆' not in player.collected_molecules:
        print("   ✓ Chapter I: Water created")
        print("   ☐ Chapter I: Perform photosynthesis")
    else:
        print("   ✓ Chapter I: Complete!")
    
    # Chapter II: Deoxyribose
    if 'Deoxyribose' not in player.collected_molecules and 'Heme' not in player.collected_molecules and 'C₆H₁₂O₆' in player.collected_molecules:
        print("   ☐ Chapter II: Synthesize deoxyribose")
        print("      Hint: Build long carbon chains to change your state, synthesize ribose, then reduce it")
        print("      Hint: 1+1=2; 2+4=6; 6+2=8; 8+2=10; 10+8=18")
        print("   ☐ Chapter II: Find Heme")
    elif 'Deoxyribose' in player.collected_molecules and 'Heme' not in player.collected_molecules and 'C₆H₁₂O₆' in player.collected_molecules:
        print("   ✓ Chapter II: Synthesize deoxyribose")
        print("   ☐ Chapter II: Find Heme")
    elif 'Deoxyribose' not in player.collected_molecules and 'Heme' in player.collected_molecules and 'C₆H₁₂O₆' in player.collected_molecules:
        print("   ☐ Chapter II: Synthesize deoxyribose")
        print("      Hint: Build long carbon chains to change your state, synthesize ribose, then reduce it")
        print("      Hint: 1+1=2; 2+4=6; 6+2=8; 8+2=10; 10+8=18")
        print("   ✓ Chapter II: Find Heme")
    elif 'Deoxyribose' in player.collected_molecules and 'Heme' in player.collected_molecules:
        print("   ✓ Chapter II: Complete!")
    
    # Chapter III: DNA Bases
    dna_bases = {'Adenine', 'Guanine', 'Cytosine', 'Thymine'}
    collected_bases = dna_bases & player.collected_molecules
    if len(collected_bases) < 4 and 'Deoxyribose' in player.collected_molecules:
        print(f"   ☐ Chapter III: Collect DNA bases ({len(collected_bases)}/4)")
        print("      Hint: Explore the cemetery")
    elif len(collected_bases) == 4:
        print("   ✓ Chapter III: Complete!")
    
    # Chapter IV: ATP
    if 'ATP' not in player.collected_molecules and len(collected_bases) == 4:
        print("   ☐ Chapter IV: Synthesize ATP")
        print("      Hint: Adenine + Ribose + Phosphate groups")
    elif 'ATP' in player.collected_molecules:
        print("   ✓ Chapter IV: Complete!")
    
    # Chapter V: Amino Acids
    amino_acids = {'Glycine', 'Alanine', 'Valine', 'Leucine', 'Isoleucine', 'Proline',
                   'Phenylalanine', 'Tryptophan', 'Tyrosine', 'Serine', 'Threonine',
                   'Cysteine', 'Methionine', 'Asparagine', 'Glutamine', 'Aspartate',
                   'Glutamate', 'Lysine', 'Arginine', 'Histidine'}
    collected_aa = amino_acids & player.collected_molecules
    if len(collected_aa) < 20 and 'Urea' not in player.collected_molecules and 'ATP' in player.collected_molecules:
        print(f"   ☐ Chapter V: Collect amino acids ({len(collected_aa)}/20)")
        print("      Hint: Explore the labyrinth thoroughly")
        print("   ☐ Chapter V: Synthesize urea")
    elif len(collected_aa) < 20 and 'Urea' in player.collected_molecules and 'ATP' in player.collected_molecules:
        print(f"   ☐ Chapter V: Collect amino acids ({len(collected_aa)}/20)")
        print("      Hint: Explore the labyrinth thoroughly")
        print("   ✓ Chapter V: Synthesize urea")
    elif len(collected_aa) == 20 and 'Urea' not in player.collected_molecules and 'ATP' in player.collected_molecules:
        print("   ✓ Chapter V: Collect amino acids")
        print("   ☐ Chapter V: Synthesize urea")
    elif len(collected_aa) == 20 and 'Urea' in player.collected_molecules:
        print("   ✓ Chapter V: Complete!")
    
    # Chapter VI: POPC
    if 'POPC' not in player.collected_molecules and len(collected_aa) == 20:
        print("   ☐ Chapter VI: Find POPC (membrane lipid)")
        print("      Hint: Defeat the Dark Matter Titan")
    elif 'POPC' in player.collected_molecules:
        print("   ✓ Chapter VI: Complete!")
    
    # Side quests
    print("\n🔍 SIDE QUESTS:")
    if len(player.discovered_commands) < len(PYTHON_COMMANDS):
        print(f"   ☐ Discover all Python commands ({len(player.discovered_commands)}/{len(PYTHON_COMMANDS)})")
    else:
        print(f"   ✓ Discover all Python commands")
    
    if len(player.visited_locations) < len(WORLD):
        print(f"   ☐ Explore the entire world ({len(player.visited_locations)}/{len(WORLD)})")
    else:
        print(f"   ✓ Explore the entire world")
    
    print("═" * 70)

def show_detailed_stats(player):
    """Show comprehensive game statistics"""
    clear_screen()
    print("\n" + "═" * 70)
    print(" " * 20 + "📊 DETAILED STATISTICS 📊")
    print("═" * 70)
    # Exploration stats
    print("\n🗺️  EXPLORATION:")
    print(f"   Locations visited: {len(player.visited_locations)}/{len(WORLD)}")
    print(f"   Rooms cleared: {len(player.rooms_cleared)}")
    # Collection stats
    print("\n🧬 COLLECTION:")
    print(f"   Key molecules: {len(player.collected_molecules & REQUIRED_MOLECULES)}/{len(REQUIRED_MOLECULES)}")
    print(f"   Total unique molecules handled: {len(player.collected_molecules)}")
    # Combat stats
    print("\n⚔️  COMBAT:")
    print(f"   Enemies defeated: {len(player.rooms_cleared)}")
    print(f"   Final damage range: {player.min_damage}-{player.max_damage}")
    # Resources
    print("\n💎 RESOURCES:")
    print(f"   Energy: {player.energy}")
    print(f"   Silicon atoms: {player.silicon_atoms}")
    # Discovery
    print("\n💻 DISCOVERY:")
    print(f"   Python commands: {len(player.discovered_commands)}/{len(PYTHON_COMMANDS)}")
    # Achievements
    unlocked = sum(1 for data in ACHIEVEMENTS.values() if data['unlocked'])
    print(f"\n🏆 ACHIEVEMENTS:")
    print(f"   Unlocked: {unlocked}/{len(ACHIEVEMENTS)}")
    for name, data in ACHIEVEMENTS.items():
        status = "✓" if data['unlocked'] else "☐"
        print(f"   {status} {data['name']}: {data['desc']}")

    print("\n" + "═" * 70)
    input("\nPress ENTER to return...")

#def normalise_input(raw):
#    """Normalise player input for flexible matching."""
#    text = raw.strip().lower()
#    
#    parts = text.split(None, 1) 
#    if not parts:
#        return ""
#    
#    verb = parts[0]
#    
#    if len(parts) == 1:
#        return verb  
#    
#    argument = parts[1]
#    
#    # Normalise subscript digits to regular digits
#    subscript_map = str.maketrans('₀₁₂₃₄₅₆₇₈₉', '0123456789')
#    argument = argument.translate(subscript_map)
#    
#    # Replace spaces with underscores (so "energy well" -> "energy_well")
#    argument = argument.replace(' ', '_')
#    
#    # Capitalise each word segment (so "energy_well" -> "Energy_Well")
#    argument = '_'.join(word.capitalize() for word in argument.split('_'))
#    
#    if argument == 'Energy':
#        argument = argument.lower()
#
#    return f"{verb} {argument}"

def normalise_input(raw):
    """Lowercase the verb only; keep arguments as typed."""
    subscript_map = str.maketrans('₀₁₂₃₄₅₆₇₈₉', '0123456789')
    parts = raw.strip().translate(subscript_map).split()
    if not parts:
        return ""
    verb = parts[0]
    if verb.lower().startswith('python.'):
        verb = 'python.' + verb[7:]      # keep case inside the call
    else:
        verb = verb.lower()
    return " ".join([verb] + parts[1:])

def match_name(text, candidates):
    """Case-insensitive match; spaces and underscores are equivalent."""
    wanted = text.strip().lower().replace(' ', '_')
    for c in candidates:
        if c.lower().replace(' ', '_') == wanted:
            return c
    return None

def find_apparatus(text, apparatuses):
    """Find an apparatus by its key ('Bromation_Device'), its displayed name
    ('Bromation Device (Methane)') or the displayed name without the
    bracket ('Bromation Device'). Case-insensitive; spaces = underscores."""
    import re
    def norm(s):
        return re.sub(r'\s+', '_', s.strip().lower())
    def strip_bracket(s):
        return re.sub(r'\s*\(.*?\)', '', s)
    wanted = {norm(text), norm(strip_bracket(text))}
    for key, data in apparatuses.items():
        names = {norm(key), norm(data['name']), norm(strip_bracket(data['name']))}
        if wanted & names:
            return key
    return None

def game_loop():
    """Main game loop"""
    player = Player()
    show_location(player)
    game_loop_with_player(player)

def game_loop_with_player(player):
    """Main game loop with an existing player (save-file)"""
    while True:
        locked = False
        try:
            # Check for pending decays BEFORE getting input
            if player._pending_decay and player._pending_decay_item:
                # Process the pending decay
                with player.inventory_lock:
                    if player._pending_decay_item and not player._pending_decay_item._is_decaying:
                        player._pending_decay_item._perform_decay()
                    player._pending_decay = False
                    player._pending_decay_item = None

            raw = input("\n➤ ")
            command = normalise_input(raw)
            if not command:
                continue
            
            player.inventory_lock.acquire()
            locked = True
            parts = command.split()
            cmd = parts[0]
            args = parts[1:]

            # Movement commands
            if cmd in ['north', 'n', 'south', 's', 'east', 'e', 'west', 'w', 'up', 'u', 'down', 'd']:
                direction_map = {'n': 'north', 's': 'south', 'e': 'east', 'w': 'west', 'u': 'up', 'd': 'down'}
                direction = direction_map.get(cmd, cmd)
                move_player(player, direction)
                check_achievements(player)
            
            # Look around
            elif cmd in ['look', 'l']:
                show_location(player)
            
            # Combat
            elif cmd in ['enemies', 'enemy']:
                list_enemies(player)
            
            elif cmd == 'annihilate':
                if args:
                    try:
                        enemy_num = int(args[0])
                        fight_antimatter(player, enemy_num)
                    except ValueError:
                        print("\nSpecify enemy number (e.g., 'annihilate 1')")
                else:
                    print("\nAnnihilate which enemy? Use 'enemies' to see list.")
            
            elif cmd == 'attack':
                if args:
                    try:
                        enemy_num = int(args[0])
                        loc = WORLD[player.location]
                        enemies = loc.get('enemies', [])
                        active_enemies = [e for e in enemies if not e.defeated]

                        if enemy_num >= 1 and enemy_num <= len(active_enemies):
                            enemy = active_enemies[enemy_num - 1]
                            # Check if it's a boss BEFORE attacking
                            is_boss = isinstance(enemy, DarkMatterEnemy) and enemy.max_hp >= 40
                            attack_dark_matter(player, enemy_num)
                            # Only check boss achievement if the enemy was defeated
                            if is_boss and enemy.defeated:
                                check_achievements(player, 'boss_defeated')
                            # Always check general achievements after combat
                            check_achievements(player)
                        else:
                            print("\n❌ Attack which enemy? Use 'enemies' to see list.")
                    except ValueError:
                        print("\n❌ Specify enemy number (e.g., 'attack 1')")
                else:
                    print("\n❌ Attack which enemy? Use 'enemies' to see list.")
                
            elif cmd == 'dissolve':
                if len(args) >= 2:
                    try:
                        enemy_num = int(args[0])
                        mol_key = find_molecule(args[1])
                        if mol_key is None:
                            print(f"\n❌ Unknown molecule: {args[1]}")
                        else:
                            dissolve_crystal(player, enemy_num, mol_key)
                    except ValueError:
                        print("\nUsage: dissolve <enemy#> <molecule>")
                else:
                    print("\nUsage: dissolve <enemy#> <molecule>")
                    print("Example: dissolve 1 HCl")

            # Collect items
            elif cmd in ['collect', 'take']:
                if args:
                    text = ' '.join(args)
                    if text.lower() in ('all', 'energy'):
                        target = text.lower()
                    else:
                        target = (match_name(text, WORLD[player.location]['items'])
                                or find_molecule(text) or text)
                    collect_item(player, target)
                    check_achievements(player)
                else:
                    print("\n❌ Collect what? (e.g., 'collect O2')")

            # Drop/Put items
            elif cmd in ['drop', 'put']:
                if not args:
                    print("\nDrop what? (e.g., 'drop O2' or 'put U-238 on Uranium_Reactor')")
                else:
                    joiners = ('in', 'into', 'on', 'onto')
                    idx = next((i for i, a in enumerate(args) if a.lower() in joiners), None)
                    if idx and idx < len(args) - 1:
                        item_text = ' '.join(args[:idx])
                        item_key = find_molecule(item_text) or item_text
                        room_apps = WORLD[player.location].get('apparatuses', {})
                        target = find_apparatus(' '.join(args[idx+1:]), room_apps)
                        if target is None:
                            if room_apps:
                                names = ', '.join(a['name'] for a in room_apps.values())
                                print(f"\n❌ There is no such apparatus here. Available: {names}")
                            else:
                                print("\n❌ There is no apparatus in this room.")

                        else:
                            drop_item(player, item_key, target)
                    else:
                        text = ' '.join(args)
                        drop_item(player, find_molecule(text) or text)

            # Inventory
            elif cmd in ['inventory', 'inv', 'i']:
                show_inventory(player)
            
            # Reactions
            elif cmd in ['reactions', 'react']:
                if cmd == 'reactions':
                    show_reactions(player)
                elif args:
                    try:
                        reaction_num = int(args[0])
                        perform_reaction(player, reaction_num)
                        check_achievements(player, 'reaction')
                    except ValueError:
                        print("\nPlease specify a reaction number (e.g., 'react 1')")
                else:
                    print("\nSpecify a reaction number (e.g., 'react 1'). Use 'reactions' to see options.")

            # Map
            elif cmd in ['map', 'm']:
                show_full_map(player)
            
            # Examine
            elif cmd in ['examine', 'inspect', 'search']:
                examine_room(player)

            # Transform state
            elif cmd == 'transform':
                if args:
                    transform_state(player, args[0].lower())
                else:
                    print("\nTransform into what? (gas, liquid, solid or plasma)")

            # Fusion reactions
            elif cmd in ['fusion', 'fuse']:
                if cmd == 'fusion':
                    show_fusion_reactions(player)
                elif args:
                    try:
                        fusion_num = int(args[0])
                        if perform_fusion(player, fusion_num):
                            check_achievements(player, 'fusion')
                    except ValueError:
                        print("\nPlease specify a fusion number (e.g., 'fuse 1')")
                else:
                    print("\nSpecify a fusion number. Use 'fusion' to see options.")

            # Status
            elif cmd == 'status':
                show_status(player)
            
            # Python commands
            elif command.startswith('python.'):
                if command == 'python.help()':
                    show_python_help(player)
                else:
                    execute_python_command(player, command)

            elif cmd == 'clear':
                clear_screen()

            elif cmd == 'quest' or cmd == 'quests':
                show_quest_log(player)

            elif cmd == 'achievements':
                print("\n" + "═" * 70)
                print("🏆 ACHIEVEMENTS")
                print("═" * 70)
                
                unlocked = [(name, data) for name, data in ACHIEVEMENTS.items() if data['unlocked']]
                locked = [(name, data) for name, data in ACHIEVEMENTS.items() if not data['unlocked']]
                
                print(f"\nUnlocked: {len(unlocked)}/{len(ACHIEVEMENTS)}")
                
                if unlocked:
                    print("\n✅ UNLOCKED:")
                    for name, data in unlocked:
                        print(f"   {data['name']}: {data['desc']}")
                
                if locked:
                    print("\n🔒 LOCKED:")
                    for name, data in locked:
                        print(f"   ???: {data['desc']}")
                
                print("═" * 70)

            # Help
            elif cmd in ['help', 'h', '?']:
                show_help()
            
             # Save game
            elif cmd == 'save':
                save_game(player)

            # Progress tracking
            elif cmd == 'progress':
                show_progress_to_life(player)

            # Win condition
            elif cmd == 'ascend':
                has_won, missing = check_win_condition(player)
                if has_won:
                    play_ending_animation(player)
                    print("\n🎮 Game completed! Thank you for playing!")
                    time.sleep(3)
                    clear_screen()
                    break
                else:
                    print("\n❌ You cannot ascend yet!")
                    print("   You still need to collect:")
                    for mol in missing:
                        print(f"     • {mol}")
                    print("\n   Type 'progress' to see your current progress.")

            # Quit
            elif cmd in ['quit', 'exit']:
                # Cancel all active decay timers
                for item_id, radioactive_item in list(player.decay_timers.items()):
                    radioactive_item.cancel_timer()
                player.decay_timers.clear()
                print("\n👋 Thanks for playing Molecular Odyssey!")
                time.sleep(3)
                clear_screen()
                break
            
            else:
                print(f"\n❌ Unknown command: '{command}'")
                print(f"💡 Type 'help' to see all available commands")
            
                suggestions = []
                if 'go' in cmd or 'move' in cmd or 'walk' in cmd:
                    suggestions.append("Try: north, south, east, west, up, down")
                if 'get' in cmd or 'pick' in cmd or 'grab' in cmd:
                    suggestions.append("Try: collect <item>")
                if 'use' in cmd:
                    suggestions.append("Try: put <item> on <apparatus>")
                if 'fight' in cmd or 'kill' in cmd:
                    suggestions.append("Try: attack <number> or annihilate <number>")
            
                if suggestions:
                    print(f"💡 Did you mean? {suggestions[0]}")

        except (KeyboardInterrupt, EOFError):
            print("\n")  
            for item_id, radioactive_item in list(player.decay_timers.items()):
                radioactive_item.cancel_timer()
            player.decay_timers.clear()
            print("\n\n👋 Thanks for playing Molecular Odyssey!")
            time.sleep(3)
            clear_screen()
            break
        except Exception as e:
            print(f"\n⚠️  An error occurred: {e}")
        finally:
            if locked:
                player.inventory_lock.release()

def tutorial_mode():
    """Interactive tutorial for first-time players"""
    clear_screen()
    print("\n" + "═" * 70)
    print(" " * 25 + "📚 TUTORIAL MODE")
    print("═" * 70)
    print()

    slow_print("Welcome to Molecular Odyssey! Let's learn the basics...", 0.03)
    print()
    time.sleep(1)

    # Movement tutorial
    print("\n" + "─" * 70)
    print("LESSON 1: MOVEMENT")
    print("─" * 70)
    slow_print("You can move using directional commands:", 0.03)
    print("  • north, south, east, west (or n, s, e, w)")
    print("  • up, down (or u, d)")
    print()
    slow_print("Try it now! The tutorial will continue automatically.", 0.03)
    time.sleep(2)
    print()

    player = Player()
    # Start in a special tutorial room
    WORLD['Tutorial_Room'] = {
        'name': 'Tutorial Room',
        'description': 'A safe room for learning. A glowing exit leads east.',
        'exits': {'east': 'Void'},
        'items': ['energy', 'energy', 'O2', 'H2'],
        'required_state': None,
        'hidden_exits': {},
        'apparatuses': {},
        'coords': (-1, 0, 0),
        'hidden_commands': [],
        'enemies': []
    }
    player.location = 'Tutorial_Room'
    show_location(player)

    # Wait for movement
    moved = False
    while not moved:
        command = input("\n➤ ").lower().strip()
        if command in ['east', 'e']:
            player.location = 'Void'
            moved = True
            clear_screen()
            print("\n✅ Great! You've learned to move!")
        else:
            print("💡 Try typing 'east' or 'e'")

    time.sleep(1)

    # Collection tutorial
    print("\n" + "─" * 70)
    print("LESSON 2: COLLECTING ITEMS")
    print("─" * 70)
    slow_print("You can collect molecules and energy with 'collect':", 0.03)
    print("  • collect <item>  - Collect a specific item")
    print("  • collect all     - Collect everything in the room")
    print()
    slow_print("Let's go back and collect the items we saw!", 0.03)
    print()
    time.sleep(2)

    player.location = 'Tutorial_Room'
    show_location(player)

    collected = False
    while not collected:
        command = input("\n➤ ").lower().strip()
        if command.startswith('collect'):
            parts = command.split()
            if len(parts) > 1:
                target = parts[1] if parts[1] in ('all', 'energy') else find_molecule(parts[1]) or parts[1]
                collect_item(player, target)
                if len(player.inventory) > 0 or player.energy > 0:
                    collected = True
                    print("\n✅ Perfect! You now have items!")
                    time.sleep(1)
        else:
            print("💡 Try 'collect all' or 'collect energy'")

    # Inventory tutorial
    print("\n" + "─" * 70)
    print("LESSON 3: CHECKING YOUR INVENTORY")
    print("─" * 70)
    slow_print("Use 'inventory' (or 'inv') to see what you have:", 0.03)
    print()
    time.sleep(2)
    inven = False
    while not inven:
        command = input("\n➤ ").lower().strip()
        if command in ['inventory', 'inv']:
            show_inventory(player)
            inven = True
            print("\n✅ Perfect! You have opened your inventory!")
            time.sleep(2)
        else:
            print("💡 Try 'inventory' or 'inv'")

    # Reaction tutorial
    print("\n" + "─" * 70)
    print("LESSON 4: CHEMICAL REACTIONS")
    print("─" * 70)
    slow_print("You can perform reactions to create new molecules:", 0.03)
    print("  • reactions  - See available reactions")
    print("  • react <#>  - Perform a numbered reaction")
    print()
    slow_print("You need the right molecules and often energy to react.", 0.03)
    print()
    time.sleep(4)

    # State transformation tutorial
    print("\n" + "─" * 70)
    print("LESSON 5: STATE TRANSFORMATION")
    print("─" * 70)
    slow_print("You can transform your state using the 'transform' command:", 0.03)
    print("  • transform gas     - Become gaseous")
    print("  • transform liquid  - Become liquid")
    print("  • transform solid   - Become solid")
    print("  • transform plasma  - Become ionized (costs energy)")
    print()
    slow_print("Some areas require specific states:", 0.03)
    print()
    time.sleep(4)

    # Help reminder
    print("\n" + "─" * 70)
    print("LESSON 6: GETTING HELP")
    print("─" * 70)
    slow_print("Remember, you can always type 'help' for commands!", 0.03)
    print()
    time.sleep(4)

    print("\n" + "═" * 70)
    slow_print("Tutorial complete! You're ready for your journey!", 0.03)
    print("═" * 70)
    print()
    input("Press ENTER to begin the full game...")

    # Clean up tutorial room
    del WORLD['Tutorial_Room']

    # Start the real game
    intro_story()
    game_loop()

def main():
    """Main entry point"""
    clear_screen()
    print("\n")
    print("╔" + "═" * 94 + "╗")
    print("║" + " " * 39 + "MOLECULAR ODYSSEY" + " " * 38 + "║")
    print("╚" + "═" * 94 + "╝")
    print()
    print(" " * 34 + "🧬 A Chemical Text-Adventure 🧬")
    print()
    print(" " * 37 + "Created by Leon Völcker")
    print(" " * 39 + "©2025 Leon Völcker")
    print()
    print("─" * 95)
    print()
    print("In this game you will play as a Hydrogen Molecule (H₂).")
    print("Your goal is to collect atoms and molecules to gather the building blocks of life.")
    print()
    print("🎯 WINNING CONDITION:")
    print("   Collect all key molecules needed to create life:")
    print("   • Water, Glucose, Deoxyribose, ATP, Chlorophyll, Heme, Urea, POPC")
    print("   • DNA Bases: Adenine, Guanine, Thymine, Cytosine")
    print("   • All 20 Proteinogenic Amino Acids")
    print()
    print("🎮 GAMEPLAY:")
    print("   • Move around the world using directional commands")
    print("   • Collect molecules and perform chemical reactions")
    print("   • Transform your state (gas/liquid/solid/plasma)")
    print("   • Fight enemies using energy and special molecules")
    print("   • Discover hidden commands and secrets")
    print()
    print("💡 Type 'help' anytime to see all available commands")
    print()
    print("─" * 95)
    print()
    print("  🎮 'start'    - Begin your molecular journey")
    print("  📚 'tutorial' - Start with a guided tutorial")
    print("  💾 'load'     - Continue a saved game")
    print("  🚪 'quit'     - Exit")
    print()

    while True:
        command = input("➤ ").lower().strip()
        if command == 'start':
            clear_screen()
            intro_story()
            game_loop()
            break
        elif command == 'tutorial':
            clear_screen()
            tutorial_mode()
            break
        elif command == 'load':
            clear_screen()
            player = load_game()
            if player:
                print("\n🎮 Welcome back to your molecular journey!")
                time.sleep(0.5)
                show_location(player)
                game_loop_with_player(player)
                break
        elif command in ['quit', 'exit']:
            print("\n👋 Goodbye! Thanks for your interest in Molecular Odyssey!")
            time.sleep(3)
            clear_screen()
            break
        else:
            print("❌ Invalid command. Type 'start', 'load', or 'quit'")

if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\n👋 Goodbye!")
