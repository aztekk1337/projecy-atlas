"""Atlas factor display, driven by the same observations used by the collector."""

import pandas as pd
import streamlit as st

from oracle_factors import GROUPS


def factor_panel(snapshot, estimate):
    measured = snapshot["measured"]
    st.caption(f"{len(measured)} of {sum(map(len, GROUPS.values()))} candidate factors measured")
    if "probability_yes" in estimate:
        p = estimate["probability_yes"]
        st.progress(p, text=f"YES {p:.1%}  ·  NO {1 - p:.1%}")
    with st.expander("Why Oracle predicts this"):
        if "probability_yes" in estimate:
            st.write(f"The Gaussian model estimates a settlement average of "
                     f"${estimate['mean']:,.4f} with a standard deviation of "
                     f"${estimate['sd']:,.4f}. It incorporates "
                     f"{estimate['observed_count']} official settlement-window observations.")
            sensitivity = measured["Probability sensitivity"]["value"]
            st.caption(f"Local sensitivity is {100 * sensitivity:.3g} percentage points per $1 index move "
                       "with measured volatility and the official partial sum held fixed.")
        else:
            st.write(estimate["reason"])
        st.caption("Candidate values below are measurements. Their directional contributions and historical "
                   "usefulness require a fitted model and an independent evaluation.")
    with st.expander("Live factor breakdown"):
        rows = []
        for group, names in GROUPS.items():
            for name in names:
                item = measured.get(name)
                rows.append({"Group": group, "Factor": name,
                             "Value": f"{item['value']:.6g}" if item else "—",
                             "Source": item["source"] if item else "—",
                             "Age (s)": f"{item['age_seconds']:.2f}" if item else "—",
                             "Status": item["role"] if item else "Unavailable"})
        st.dataframe(pd.DataFrame(rows), hide_index=True)
