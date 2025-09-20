# The Impact of Decisive Late Goals on Subsequent Match Performance in Football

A data-driven analysis investigating whether late goals (≥90th minute) in Premier League matches create momentum effects that influence team performance in subsequent matches.

## Overview

This small study analyzed all 380 Premier League matches from the 2024/25 season to test whether teams experiencing decisive late goals perform differently in their next match. The analysis revealed a counterintuitive "reverse momentum" effect, though results were not statistically significant.

## Key Findings

- **No evidence** for traditional momentum effects from late goals
- Teams with "negative" late-goal experiences actually performed slightly better in their next match
- Effect was not statistically significant (p = 0.195)

## Data Source

- **Source**: Understat.com shot-level data
- **Coverage**: All 380 Premier League matches, 2024/25 season
- **Analysis Unit**: Team-match level (760 observations)

## Usage

### Requirements
```
pandas>=1.5.0
scipy>=1.9.0
requests>=2.28.0
matplotlib>=3.5.0
```

### Quick Start
1. **Run the data collection script:**
   ```bash
   python data_collection.py --league EPL --season 2024
   ```

2. **Run the analysis:**
Open `momentum_analysis.ipynb` for interactive analysis with visualizations.

## Results

The analysis found no statistically significant momentum effects from late goals in Premier League football. Instead of traditional momentum, the data suggested a potential "bounce-back" effect where teams respond to setbacks with improved performance.

## Citation

If you use this analysis in your research, please cite:

```
Colson, V. (2025). The Impact of Decisive Late Goals on Subsequent Match Performance in Football
Fontys University of Applied Sciences.
```

## License

This project is for educational and research purposes. Data sourced from Understat.com.
