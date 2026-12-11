"""Configurare MinFin. Regulile neverificate rămân explicit neconfigurate."""
MF_BASE = 'https://mf.gov.md'
CATALOG_AN = MF_BASE + '/ro/content/catalogul-de-date-deschise-al-mf-pentru-anul-{an}'
CATALOG_CURENT = MF_BASE + '/ro/ministerul-finan%C8%9Belor/catalogul-de-date-deschise-al-ministerului-finan%C8%9Belor'
AN_START = 2015
TTL = 3600
TIMEOUT = 60
# Completați cu valorile CONFIG din R, dacă identificarea după etichetă nu reușește.
CODURI_BPN = {'venituri': '1', 'cheltuieli': '2+3', 'venituri_fiscale': '11'}
ETICHETE_BPN = {'venituri': ('venituri totale','total venituri','venituri total'), 'cheltuieli': ('cheltuieli totale','total cheltuieli','cheltuieli total','cheltuieli si active nefinanciare','total cheltuieli si active nefinanciare')}
# None = detectare strictă din antet; alternativ: 'mil. lei', 'mii lei', 'lei'.
UNITATE_BPN = None
# Exemplu structură regulă: {'foaie': '...', 'celula': 'E23', 'unitate': 'mil. lei', 'eticheta': 'total'}
REGULI_DATORIE = {
    'interna': {'foaie': 0, 'celula': 'E23', 'interval': 'A23:E23', 'unitate': 'mil. lei', 'eticheta': r'^total\s*[:*]?$'},
    'externa': {'foaie': 0, 'celula': 'K11', 'interval': 'A11:K11', 'unitate': 'mil. lei', 'eticheta': r'soldul datoriei de stat externe'},
}
