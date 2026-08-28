# Model Comparison Report

## Dataset
- Total transactions: 284,807
- Fraud transactions: 492 (0.1727%)
- Train size: 227,845 | Test size: 56,962
- Split strategy: Chronological (by Time column), 80/20

## Contamination Sweep (Isolation Forest)
| Contamination | F1 | PR-AUC |
|---|---|---|
| 0.001 | 0.0000 | 0.0231 |
| 0.0015 | 0.0000 | 0.0231 |
| 0.002 | 0.0000 | 0.0231 |
| 0.0025 | 0.0000 | 0.0231 |
| 0.003 | 0.0093 | 0.0231 |
| 0.005 | 0.0379 | 0.0231 |

Selected contamination: 0.005

## Test Set Results

| Metric | Isolation Forest (Unsupervised) | RandomForest (Supervised Baseline) |
|---|---|---|
| PR-AUC | 0.0483 | 0.8153 |
| ROC-AUC | 0.9477 | 0.9849 |
| Precision | 0.0580 | 0.9818 |
| Recall | 0.1733 | 0.7200 |
| F1 Score | 0.0870 | 0.8308 |

## Confusion Matrices

Isolation Forest:
[[56676   211]
 [   62    13]]

RandomForest:
[[56886     1]
 [   21    54]]

## Interpretation
Isolation Forest was trained without access to fraud labels, simulating a realistic
scenario where labeled fraud data is delayed or incomplete. The RandomForest baseline,
trained with full label access, represents a performance ceiling for comparison.
The gap between the two models quantifies the cost of operating in an unsupervised
setting versus a fully supervised one.