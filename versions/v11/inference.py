"""Registered paired power, refinement-aware intervals and world-mass bounds."""
from __future__ import annotations
import math
import numpy as np
from scipy.stats import norm,t,chi2,beta

FAMILIES={'primary':dict(m=960,alpha=.025,reserve=8192),
          'secondary':dict(m=8192,alpha=.005,reserve=16384)}


def _vector(values,expected=None):
    x=np.asarray(values,dtype=np.float64)
    if x.ndim!=1 or len(x)<2 or not np.isfinite(x).all() or (expected is not None and len(x)!=expected):
        raise ValueError('Complete finite paired path vector required; no dropped or zero-filled failures')
    return x


def freeze_power(contrasts,*,family,expected_ids,stage,variance_confidence=.95):
    if family not in FAMILIES or stage!='pilot' or set(contrasts)!=set(expected_ids) or not contrasts:
        raise ValueError('The complete independent pilot family must be declared before final outcomes')
    setting=FAMILIES[family]
    if len(contrasts)>setting['m'] or variance_confidence!=.95:raise ValueError('Registered multiplicity or variance confidence changed')
    rows=[];maximum=2048;zero=[]
    for key in sorted(contrasts):
        row=contrasts[key];differences=_vector(row['differences'],512)
        reference=float(row['reference_gdp'])
        if not math.isfinite(reference) or reference<=0:raise ValueError('Independent positive frozen GDP scale required')
        sd=float(np.std(differences,ddof=1));target=.01*reference
        sd_upper=sd*math.sqrt(511/chi2.ppf(1-variance_confidence,511))
        z=float(norm.ppf(1-setting['alpha']/(2*setting['m'])))
        required={str(power):math.ceil(((z+norm.ppf(power))*sd_upper/target)**2) for power in (.8,.9)}
        if sd==0:
            zero.append(key);required={str(power):setting['reserve'] for power in (.8,.9)}
        maximum=max(maximum,required['0.9'])
        rows.append(dict(id=key,paired_sd=sd,upper_paired_sd=sd_upper,reference_gdp=reference,
            material_effect=target,required_n=required,zero_variance=sd==0))
    proposed=1<<(max(2048,maximum)-1).bit_length()
    return dict(schema='ai-race-v11/power-lock/1',family=family,multiplicity=setting['m'],
        family_alpha=setting['alpha'],pilot_paths=512,target_power=.9,variance_confidence=variance_confidence,
        proposed_n=proposed,locked_n=proposed if proposed<=32768 and not zero else None,
        power_ensured=proposed<=32768 and not zero,zero_variance_diagnostics_required=zero,
        status='power_not_ensured' if proposed>32768 else ('zero_variance_unresolved' if zero else 'fixed_n_locked'),
        contrasts=rows,scope='Gaussian planning/variance approximation; no final outcomes used')


def paired_contrast(values,refinement_values,*,family,locked_n,reference_gdp,stage):
    if family not in FAMILIES or stage!='final' or locked_n<2048 or locked_n>32768 or locked_n&(locked_n-1):
        raise ValueError('Independent fixed-N final data and registered family required')
    x=_vector(values,locked_n);refinement=_vector(refinement_values,128)
    scale=float(reference_gdp)
    if not math.isfinite(scale) or scale<=0:raise ValueError('Positive independently frozen reference GDP required')
    setting=FAMILIES[family];mean=float(np.mean(x));se=float(np.std(x,ddof=1)/math.sqrt(len(x)))
    radius=float(t.ppf(1-setting['alpha']/(2*setting['m']),len(x)-1))*se
    change=float(np.mean(refinement));change_se=float(np.std(refinement,ddof=1)/math.sqrt(128))
    numerical_radius=abs(change)+float(t.ppf(1-.01/(2*setting['m']),127))*change_se
    lower,upper=mean-radius-numerical_radius,mean+radius+numerical_radius
    numerical_pass=numerical_radius<=.0025*scale
    verdict='positive' if numerical_pass and lower>0 else ('negative' if numerical_pass and upper<0 else 'unresolved')
    return dict(mean=mean,standard_error=se,n=locked_n,multiplicity=setting['m'],family_alpha=setting['alpha'],
        statistical_interval=[mean-radius,mean+radius],refinement_mean=change,
        numerical_uncertainty_radius=numerical_radius,numerical_precision_passed=numerical_pass,
        simultaneous_interval=[lower,upper],verdict=verdict,material_positive=verdict=='positive' and lower>=.01*scale,
        material_negative=verdict=='negative' and upper<=-.01*scale)


def world_mass(verdicts,*,conditional_width=False,expected_worlds=None):
    """One prespecified positive-mass lower-bound statement, not six tests.

    Negative and unresolved counts are descriptive. Applying this function to
    another direction requires another declared slot in the48-statement family.
    """
    values=list(verdicts)
    if any(v not in ('positive','negative','unresolved') for v in values):raise ValueError('Unknown confirmed-world verdict')
    n=len(values)
    if conditional_width:
        if expected_worlds is None or n!=expected_worlds or n<1:raise ValueError('Entire frozen conditional-IID width stratum required')
    elif n not in (16,32,64):raise ValueError('Only frozen16/32/64 primary prefixes are allowed')
    alpha=.01/(48*3)
    counts={v:values.count(v) for v in ('positive','negative','unresolved')}
    k=counts['positive'];lower=0. if k==0 else float(beta.ppf(alpha,k,n-k+1))
    threshold=.5 if conditional_width else .7
    eligible=conditional_width or n==64
    return dict(worlds=n,counts=counts,positive_mass_lower_bound=lower,
        alpha_per_bound=alpha,full_primary_population=n==64 and not conditional_width,
        threshold=threshold,positive_mass_claim=eligible and (lower>threshold if conditional_width else lower>=threshold),
        statements_consumed=1,
        scope='conditional majority' if conditional_width else ('complete primary population' if n==64 else 'declared partial prefix'))
