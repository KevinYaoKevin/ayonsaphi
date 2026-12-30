# 20 questions types pour l'assistant vocal (jeu d'évaluation)

Chaque réponse est vérifiée contre l'état mesuré de la box (règle de vérité).

| # | Question | Réponse attendue (selon l'état) |
|---|---|---|
| 1 | Est-ce que ma connexion marche ? | Fibre OK / sur 4G / hors ligne |
| 2 | Pourquoi Internet est lent ? | Explique la bascule 4G si la fibre est coupée |
| 3 | Il y a une coupure ? | Oui/non, d'après l'état |
| 4 | Depuis quand la fibre est coupée ? | Durée depuis `outage_started_at` |
| 5 | Combien de temps dure la panne ? | Idem |
| 6 | Quand est-ce que la fibre revient ? | Ne donne jamais de fausse date |
| 7 | Quand est-ce que ce sera réparé ? | Idem |
| 8 | Je suis sur quel réseau ? | Fibre ou 4G |
| 9 | Comment est le signal 4G ? | Qualité + dBm mesurés |
| 10 | Quel est le débit mobile ? | Signal mesuré (pas de chiffre inventé) |
| 11 | Combien de temps a pris la bascule ? | Durée de la dernière bascule |
| 12 | Est-ce qu'il y a eu une bascule ? | Oui/non |
| 13 | Ça marche pas ! | Résumé de l'état |
| 14 | Allume le salon | Relais 1 ON |
| 15 | Éteins la cuisine | Relais 3 OFF |
| 16 | Allume la lumière extérieure | Relais 4 ON |
| 17 | Éteins la chambre | Relais 2 OFF |
| 18 | Allume | Demande quel appareil |
| 19 | Comment va ma box ? | Résumé de l'état |
| 20 | Coupe Internet | Ne coupe rien (pas une commande domotique) |
