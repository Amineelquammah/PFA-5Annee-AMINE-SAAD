import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../app/routes.dart';
import '../../core/constants/app_strings.dart';
import '../../core/theme/app_colors.dart';
import '../../core/theme/app_theme.dart';
import '../../core/widgets/fade_slide_in.dart';
import '../../core/widgets/section_header.dart';
import '../../core/widgets/state_views.dart';
import '../../data/models/place.dart';
import '../places/places_providers.dart';
import '../places/widgets/category_style.dart';
import '../places/widgets/place_cards.dart';
import '../places/widgets/place_illustration.dart';
import 'widgets/api_status_card.dart';

/// Écran d'accueil : recherche, catégories, découverte et lieux populaires.
class HomeScreen extends ConsumerWidget {
  const HomeScreen({super.key});

  void _openExplore(
    BuildContext context,
    WidgetRef ref, {
    String query = '',
    PlaceCategory? category,
  }) {
    ref.read(exploreFilterProvider.notifier).startSearch(query: query, category: category);
    context.go(AppRoutes.explore);
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final places = ref.watch(placesProvider);

    return Scaffold(
      body: SafeArea(
        bottom: false,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(0, 12, 0, 32),
          children: [
            const _Padded(child: _HomeHeader()),
            const SizedBox(height: 24),
            _Padded(
              child: FadeSlideIn(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(AppStrings.homeWelcome, style: theme.textTheme.headlineMedium),
                    const SizedBox(height: 6),
                    Text(
                      AppStrings.homeGreeting,
                      style: theme.textTheme.bodyLarge?.copyWith(
                        color: theme.colorScheme.onSurfaceVariant,
                      ),
                    ),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 20),
            _Padded(
              child: _SearchField(onSubmitted: (query) => _openExplore(context, ref, query: query)),
            ),
            const SizedBox(height: 24),
            _Padded(
              child: FadeSlideIn(
                delay: const Duration(milliseconds: 80),
                child: _Banner(onPressed: () => _openExplore(context, ref)),
              ),
            ),
            const SizedBox(height: 28),
            const _Padded(child: SectionHeader(title: AppStrings.homeCategories)),
            const SizedBox(height: 12),
            SizedBox(
              height: 96,
              child: ListView.separated(
                scrollDirection: Axis.horizontal,
                padding: const EdgeInsets.symmetric(horizontal: 20),
                itemCount: PlaceCategory.values.length,
                separatorBuilder: (_, _) => const SizedBox(width: 12),
                itemBuilder: (context, index) {
                  final category = PlaceCategory.values[index];
                  return _CategoryTile(
                    key: ValueKey('home-category-${category.name}'),
                    category: category,
                    onTap: () => _openExplore(context, ref, category: category),
                  );
                },
              ),
            ),
            const SizedBox(height: 28),
            const _Padded(
              child: SectionHeader(
                title: AppStrings.homeDiscover,
                subtitle: AppStrings.homeDiscoverSubtitle,
              ),
            ),
            const SizedBox(height: 12),
            SizedBox(
              height: 168,
              child: ListView.separated(
                scrollDirection: Axis.horizontal,
                padding: const EdgeInsets.symmetric(horizontal: 20),
                itemCount: _themes.length,
                separatorBuilder: (_, _) => const SizedBox(width: 12),
                itemBuilder: (context, index) {
                  final item = _themes[index];
                  return _DiscoverCard(
                    item: item,
                    onTap: () => _openExplore(context, ref, category: item.category),
                  );
                },
              ),
            ),
            const SizedBox(height: 28),
            _Padded(
              child: SectionHeader(
                title: AppStrings.homePopular,
                subtitle: AppStrings.homePopularSubtitle,
                actionLabel: AppStrings.seeAll,
                onAction: () => _openExplore(context, ref),
              ),
            ),
            const SizedBox(height: 12),
            SizedBox(
              height: 276, // tarif sur deux lignes au plus
              child: switch (places) {
                AsyncData(:final value) => ListView.separated(
                  key: const Key('popular-places'),
                  scrollDirection: Axis.horizontal,
                  padding: const EdgeInsets.symmetric(horizontal: 20),
                  itemCount: value.where((place) => place.isPopular).length,
                  separatorBuilder: (_, _) => const SizedBox(width: 14),
                  itemBuilder: (context, index) {
                    final place = value.where((place) => place.isPopular).elementAt(index);
                    return FadeSlideIn(
                      delay: Duration(milliseconds: 60 * index.clamp(0, 5)),
                      child: PlaceCarouselCard(
                        place: place,
                        onTap: () => context.go(AppRoutes.placeDetails(place.id)),
                      ),
                    );
                  },
                ),
                AsyncError() => StateMessageView(
                  compact: true,
                  isError: true,
                  icon: Icons.cloud_off,
                  title: AppStrings.placesError,
                  message: AppStrings.placesErrorMessage,
                  actions: [
                    StateAction(
                      label: AppStrings.retry,
                      icon: Icons.refresh,
                      onPressed: () => ref.invalidate(placesProvider),
                    ),
                  ],
                ),
                _ => const LoadingView(),
              },
            ),
            const SizedBox(height: 28),
            const _Padded(
              child: SectionHeader(
                title: AppStrings.homeServiceStatus,
                subtitle: AppStrings.homeServiceStatusSubtitle,
              ),
            ),
            const SizedBox(height: 12),
            const _Padded(child: ApiStatusCard()),
          ],
        ),
      ),
    );
  }
}

class _Padded extends StatelessWidget {
  const _Padded({required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) =>
      Padding(padding: const EdgeInsets.symmetric(horizontal: 20), child: child);
}

class _HomeHeader extends StatelessWidget {
  const _HomeHeader();

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Row(
      children: [
        Container(
          width: 44,
          height: 44,
          decoration: BoxDecoration(
            gradient: const LinearGradient(
              colors: [AppColors.ochre, AppColors.terracotta],
              begin: Alignment.topLeft,
              end: Alignment.bottomRight,
            ),
            borderRadius: BorderRadius.circular(14),
          ),
          child: const Icon(Icons.mosque_outlined, color: Colors.white),
        ),
        const SizedBox(width: 12),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(AppStrings.homeTitle, style: theme.textTheme.titleMedium),
              Row(
                children: [
                  Icon(Icons.location_on_outlined, size: 15, color: theme.colorScheme.primary),
                  const SizedBox(width: 2),
                  Text(
                    AppStrings.homeLocation,
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: theme.colorScheme.onSurfaceVariant,
                    ),
                  ),
                ],
              ),
            ],
          ),
        ),
        IconButton.filledTonal(
          tooltip: AppStrings.homeSetPreferences,
          onPressed: () => context.push(AppRoutes.preferences),
          icon: const Icon(Icons.tune),
        ),
      ],
    );
  }
}

class _SearchField extends StatefulWidget {
  const _SearchField({required this.onSubmitted});

  final ValueChanged<String> onSubmitted;

  @override
  State<_SearchField> createState() => _SearchFieldState();
}

class _SearchFieldState extends State<_SearchField> {
  final _controller = TextEditingController();

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  void _submit() {
    widget.onSubmitted(_controller.text);
    _controller.clear();
    FocusScope.of(context).unfocus();
  }

  @override
  Widget build(BuildContext context) {
    return TextField(
      key: const Key('home-search'),
      controller: _controller,
      textInputAction: TextInputAction.search,
      onSubmitted: (_) => _submit(),
      decoration: InputDecoration(
        hintText: AppStrings.searchHint,
        prefixIcon: const Icon(Icons.search),
        suffixIcon: IconButton(
          tooltip: 'Rechercher',
          onPressed: _submit,
          icon: const Icon(Icons.arrow_forward),
        ),
      ),
    );
  }
}

class _Banner extends StatelessWidget {
  const _Banner({required this.onPressed});

  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    // Hauteur minimale fixe ; le texte peut l'agrandir (grandes polices).
    return ConstrainedBox(
      constraints: const BoxConstraints(minHeight: 230),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(AppTheme.cardRadius + 4),
        child: Stack(
          alignment: Alignment.bottomLeft,
          children: [
            const Positioned.fill(
              child: PlaceIllustration(category: PlaceCategory.monument, seed: 7),
            ),
            Positioned.fill(
              child: DecoratedBox(
                decoration: BoxDecoration(
                  gradient: LinearGradient(
                    begin: Alignment.topCenter,
                    end: Alignment.bottomCenter,
                    colors: [Colors.transparent, AppColors.darkBrown.withValues(alpha: 0.7)],
                  ),
                ),
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 90, 20, 20),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    AppStrings.homeBannerTitle,
                    style: theme.textTheme.headlineSmall?.copyWith(color: Colors.white),
                  ),
                  const SizedBox(height: 4),
                  Text(
                    AppStrings.homeBannerSubtitle,
                    style: theme.textTheme.bodyMedium?.copyWith(
                      color: Colors.white.withValues(alpha: 0.9),
                    ),
                  ),
                  const SizedBox(height: 12),
                  FilledButton.icon(
                    style: FilledButton.styleFrom(
                      backgroundColor: Colors.white,
                      foregroundColor: AppColors.terracotta,
                      minimumSize: const Size(48, 44),
                    ),
                    onPressed: onPressed,
                    icon: const Icon(Icons.map_outlined, size: 20),
                    label: const Text(AppStrings.homeBannerAction),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _CategoryTile extends StatelessWidget {
  const _CategoryTile({required this.category, required this.onTap, super.key});

  final PlaceCategory category;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: 78,
      child: InkWell(
        borderRadius: BorderRadius.circular(AppTheme.controlRadius),
        onTap: onTap,
        child: Column(
          children: [
            Container(
              width: 60,
              height: 60,
              decoration: BoxDecoration(
                color: category.color.withValues(alpha: 0.12),
                borderRadius: BorderRadius.circular(18),
              ),
              child: Icon(category.icon, color: category.color, size: 28),
            ),
            const SizedBox(height: 8),
            Text(
              category.pluralLabel,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: Theme.of(context).textTheme.labelMedium,
            ),
          ],
        ),
      ),
    );
  }
}

class _DiscoverTheme {
  const _DiscoverTheme(this.title, this.subtitle, this.category);

  final String title;
  final String subtitle;
  final PlaceCategory category;
}

const _themes = [
  _DiscoverTheme('Palais & médina', 'Histoire et architecture', PlaceCategory.monument),
  _DiscoverTheme('Jardins & sérénité', 'Ombre, bassins et palmiers', PlaceCategory.garden),
  _DiscoverTheme('Souks & artisanat', 'Épices, cuir et lanternes', PlaceCategory.souk),
  _DiscoverTheme('Saveurs locales', 'Grillades, tajines et thé', PlaceCategory.restaurant),
];

class _DiscoverCard extends StatelessWidget {
  const _DiscoverCard({required this.item, required this.onTap});

  final _DiscoverTheme item;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return SizedBox(
      width: 260,
      child: ClipRRect(
        borderRadius: BorderRadius.circular(AppTheme.cardRadius),
        child: Material(
          child: InkWell(
            onTap: onTap,
            child: Stack(
              fit: StackFit.expand,
              children: [
                PlaceIllustration(category: item.category, seed: item.title.length),
                DecoratedBox(
                  decoration: BoxDecoration(
                    gradient: LinearGradient(
                      begin: Alignment.centerLeft,
                      end: Alignment.centerRight,
                      colors: [AppColors.darkBrown.withValues(alpha: 0.65), Colors.transparent],
                    ),
                  ),
                ),
                Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    mainAxisAlignment: MainAxisAlignment.end,
                    children: [
                      Text(
                        item.title,
                        style: theme.textTheme.titleLarge?.copyWith(color: Colors.white),
                      ),
                      Text(
                        item.subtitle,
                        style: theme.textTheme.bodySmall?.copyWith(
                          color: Colors.white.withValues(alpha: 0.9),
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
