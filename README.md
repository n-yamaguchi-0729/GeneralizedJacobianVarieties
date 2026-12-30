# Generalized Jacobians

[![Lean verification](https://github.com/n-yamaguchi-0729/GeneralizedJacobianVarieties/actions/workflows/lean.yml/badge.svg?branch=main)](https://github.com/n-yamaguchi-0729/GeneralizedJacobianVarieties/actions/workflows/lean.yml)
[![Lean 4.37.0](https://img.shields.io/badge/Lean-4.37.0-235E77)](lean-toolchain)
[![Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-4B6A54)](LICENSE)

[Mathematical guide](https://n-yamaguchi-0729.github.io/NYLL/libraries/jacobian-varieties/) · [Entry points](Nyll/All.lean) · [Full NYLL collection](https://github.com/n-yamaguchi-0729/NYLL) · [Source browser](https://n-yamaguchi-0729.github.io/NYLL/browse/)

For a smooth proper geometrically integral curve, a modulus records how
a map on an open subset behaves at the missing points. This Lean library
constructs generalized Jacobians and their degree-one Picard torsors.
It also studies torsion pairings and the action of Frobenius on curves.

## Generalized Jacobians and conductors

### [Factorization through the degree-one Picard torsor](Nyll/JacobianVarieties/Generalized/GeneralGroupPicardOneFactorization.lean#L40)

A morphism q from U to G admits an effective Cartier modulus D over the ground field with complement U. For this D there is a unique pair consisting of a homomorphism J_D → G and an equivariant map Pic¹_D → G whose composite with the Abel map is q.

Let C be a smooth proper geometrically integral curve over any field, U a nonempty open subset and G a separated commutative group scheme locally of finite type over that field. Uniqueness concerns the pair for the chosen modulus. No rational base point is required.

### [The least conductor of a map to a commutative group](Nyll/JacobianVarieties/Generalized/GeneralGroupLocalSymbolExistence.lean#L74)

There is a unique divisor D such that a modulus E works for the map precisely when E ≥ D coefficientwise. Its coefficient is zero at every place centered in the given open set.

Work over an algebraically closed field. Take a smooth proper integral curve, a nonempty open subset U and a morphism from U to a separated commutative group scheme locally of finite type.

## Weil pairing and Frobenius

### [Perfection of the prime-to-characteristic Weil pairing](Nyll/JacobianVarieties/WeilPairing/PrimeToCharacteristicNondegeneracy.lean#L60)

The divisorial Weil pairing identifies Pic⁰(F)[n] with its group of characters valued in the n-th roots of unity. In particular, every nonzero torsion class pairs nontrivially with some other class.

Let K be algebraically closed and F a finite extension of K(x) for x transcendental over K. Assume n > 0 is invertible in K and Pic⁰(F)[n] is finite. The theorem takes principal-divisor data and the divisorial Weil pairing as inputs.

### [Reciprocal Frobenius eigenvalues on the first cohomology of a curve](Nyll/JacobianVarieties/WeilPairing/ProperFrobeniusReciprocal.lean#L37)

If Frobenius on H¹ of the geometric curve with $\mathbf Q_\ell$ coefficients has a nonzero eigenvector of eigenvalue r, it also has one of eigenvalue q/r. The proof transports the pairing on divisor classes through the Kummer comparison with the Tate module.

The curve is smooth, proper and geometrically integral over a field of q elements. Base change to an algebraic closure and take a prime ℓ invertible in the field. The statement assumes r, s ∈ $\mathbf Z_\ell$ with r ≠ 0 and rs = q. It requires no rational point over the finite field.

## Further reading

[Ordinary Jacobians at zero modulus](Nyll/JacobianVarieties/Generalized/EmptyOrdinaryComparison.lean) · [Comparison with the Picard-zero sheaf](Nyll/JacobianVarieties/Generalized/ExistingJacobianSheafRepresentation.lean) · [Extension of scalars](Nyll/JacobianVarieties/Generalized/ScalarExtensionGroupScheme.lean) · [Abel–Jacobi maps and Tate modules](Nyll/JacobianVarieties/Kummer/AbelJacobiTate.lean)

## Use this library

The [toolchain](lean-toolchain) selects **Lean 4.37.0**. The
[manifest](lake-manifest.json) pins [Mathlib](https://github.com/leanprover-community/mathlib4/tree/b19a33db3379b26e9dd8e640ee93c4f0548fca0a) at `b19a33db3379` and [Stacks](https://github.com/n-yamaguchi-0729/Stacks/tree/eb0a4de82637b391b4d9847df34c25de628507db) at `eb0a4de82637`.
Use one `Nyll` dependency per project. To combine distributions, use
[NYLL](https://github.com/n-yamaguchi-0729/NYLL) instead.

Add this block to the consuming project's `lakefile.toml`.

```toml
[[require]]
name = "Nyll"
git = "https://github.com/n-yamaguchi-0729/GeneralizedJacobianVarieties.git"
rev = "main"
```

Run `lake update Nyll` in the consuming project and commit its generated
`lake-manifest.json` to keep the resolved revisions. For the entire
distribution use `import Nyll`. For a narrower import, choose the line
you need from these examples.

```lean
import Nyll.JacobianVarieties.All
```

## Build and verification

Run these commands from the root of a checkout with the committed manifest.

```sh
lake exe cache get
lake --wfail build +Nyll
```

The first command fetches Mathlib’s cache. The second builds the `Nyll`
entry point and its imports with warnings treated as failures. This edition
contains **4,786 Lean source files** and depends on **17,588 Stacks modules**
through direct and transitive imports. These are source counts.

For verification, check the Lean build, the declaration audit, NanoDa and
Lean kernel replay in the [workflow](https://github.com/n-yamaguchi-0729/GeneralizedJacobianVarieties/actions/workflows/lean.yml).
Inspect the run for the exact commit and the outcome of each stage.
The Lean declarations specify the statements and assumptions.
Their mathematical interpretation requires separate review.

## Authorship and license

[Naganori Yamaguchi](https://github.com/n-yamaguchi-0729) sets the mathematical goals and scope, directs development and maintains NYLL. OpenAI Codex wrote the original NYLL code under his direction.

<!-- nyll-publication:credits:begin -->
Original NYLL code and documentation are copyright © 2026 Naganori Yamaguchi and released under the [Apache License 2.0](LICENSE), except where a file specifies otherwise. See [NOTICE](NOTICE) for third-party credits. Upstream authors retain their rights. An absent copyright notice does not transfer ownership to NYLL.

The source history includes work from [Anthropic’s Fermat’s Last Theorem project](https://github.com/anthropics/fermats-last-theorem), earlier FLT contributors and Mathlib. The source maps in this distribution preserve the upstream notices and earlier attributions.

[pi1 attribution](Nyll/EtaleFundamentalGroups/Pi1/ATTRIBUTION.md) · [License](Nyll/EtaleFundamentalGroups/Pi1/LICENSE) · [Historical source manifest](Nyll/EtaleFundamentalGroups/Pi1/UPSTREAM.json)

The curve and Jacobian developments adapt and extend substantial parts of Anthropic’s Fermat’s Last Theorem project.
<!-- nyll-publication:credits:end -->
